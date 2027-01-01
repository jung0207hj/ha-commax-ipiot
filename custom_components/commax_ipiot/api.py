"""Async client for the COMMAX IP Home IoT (Ruvie) cloud API.

This talks to the older Ruvie cloud backend used by the IPHomeIoT 3.x app:

* OAuth : GET https://biz.ruvie.co.kr:4000/oauth/authorize
* REST  : https://api.ruvie.co.kr:4100/v1/gateways, /v1/gateways/{no}, /v1/command

Reference implementation: jaebong-human/commax-mcp src/providers/cloud.ts

The module has no Home Assistant imports so it can be unit-tested standalone.
Passwords and tokens are never logged or included in raised error messages.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from typing import Any
from urllib.parse import quote

try:  # aiohttp is always present inside Home Assistant; optional for unit tests
    import aiohttp
except ImportError:  # pragma: no cover - exercised only in bare test envs
    aiohttp = None  # type: ignore[assignment]

try:  # normal package import inside Home Assistant
    from .const import (
        APP_VERSION,
        CLIENT_ID,
        CLIENT_SECRET,
        DEFAULT_API_BASE,
        DEFAULT_AUTH_URL,
        DEVICE_OS,
    )
except ImportError:  # standalone import (unit tests load this file directly)
    from const import (  # type: ignore[no-redef]
        APP_VERSION,
        CLIENT_ID,
        CLIENT_SECRET,
        DEFAULT_API_BASE,
        DEFAULT_AUTH_URL,
        DEVICE_OS,
    )

_LOGGER = logging.getLogger(__name__)


class CommaxApiError(Exception):
    """Generic Commax cloud API error with a safe message."""

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        code: str | None = None,
        body: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.body = body


class CommaxAuthError(CommaxApiError):
    """Login failed or the access token was rejected."""


class CommaxConnectionError(CommaxApiError):
    """The server could not be reached (DNS, timeout, TLS, network...)."""


class CommaxNoGatewayError(CommaxApiError):
    """The account authenticated but has no associated gateway."""


# ---------------------------------------------------------------------------
# Pure parsing / building helpers (unit-testable)
# ---------------------------------------------------------------------------


def parse_gateway_list(payload: Any) -> list[dict[str, Any]]:
    """Extract gateways from both response shapes.

    * {"gateways": [{"gatewayNo": "..."}]}
    * {"gateways": {"gateway": [{"gatewayNo": "..."}]}}
    * {"gateways": {"gateway": {"gatewayNo": "..."}}}
    * {"gateway": {"gatewayNo": "..."}}
    """
    if not isinstance(payload, dict):
        return []

    gateways = payload.get("gateways")
    if isinstance(gateways, list):
        return [gw for gw in gateways if isinstance(gw, dict)]
    if isinstance(gateways, dict):
        inner = gateways.get("gateway")
        if isinstance(inner, list):
            return [gw for gw in inner if isinstance(gw, dict)]
        if isinstance(inner, dict):
            return [inner]
        if "gatewayNo" in gateways:
            return [gateways]
        return []

    single = payload.get("gateway")
    if isinstance(single, dict):
        return [single]
    if isinstance(single, list):
        return [gw for gw in single if isinstance(gw, dict)]
    return []


def extract_devices(payload: Any) -> list[dict[str, Any]]:
    """Extract the raw device list from a /v1/gateways/{gatewayNo} response."""
    if not isinstance(payload, dict):
        return []

    containers: list[Any] = []
    gateway = payload.get("gateway")
    if isinstance(gateway, dict):
        containers.append(gateway.get("devices"))
    containers.append(payload.get("devices"))

    for container in containers:
        if isinstance(container, dict) and isinstance(container.get("object"), list):
            return [dev for dev in container["object"] if isinstance(dev, dict)]
        if isinstance(container, list):
            return [dev for dev in container if isinstance(dev, dict)]
    return []


def _device_is_hidden(device: dict[str, Any]) -> bool:
    visible = device.get("visible")
    if visible is None:
        return False
    if isinstance(visible, bool):
        return not visible
    if isinstance(visible, (int, float)):
        return visible == 0
    return str(visible).strip().lower() in {"false", "0", "no", "n", "hidden"}


def filter_visible_devices(devices: list[Any]) -> list[dict[str, Any]]:
    """Drop devices whose "visible" field says they are hidden."""
    return [
        dev
        for dev in devices
        if isinstance(dev, dict) and not _device_is_hidden(dev)
    ]


def normalize_device(device: dict[str, Any]) -> dict[str, Any]:
    """Return a compact device dict while keeping every subDevice field."""
    sub_devices: list[dict[str, Any]] = []
    for sub in device.get("subDevice") or []:
        if isinstance(sub, dict):
            sub_devices.append(dict(sub))

    nickname = device.get("nickname") or device.get("name") or device.get("rootDevice")
    return {
        "rootUuid": device.get("rootUuid"),
        "rootDevice": device.get("rootDevice"),
        "nickname": str(nickname) if nickname else "Commax 기기",
        "visible": device.get("visible", "true"),
        "hidden": _device_is_hidden(device),
        "subDevice": sub_devices,
    }


def build_command_payload(
    gateway_no: Any,
    device: dict[str, Any],
    subdevices: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build the POST /v1/command body (see commax-mcp cloud.ts sendCommand)."""
    sub_payload: list[dict[str, Any]] = []
    for sub in subdevices:
        if not isinstance(sub, dict):
            continue
        value = sub.get("value")
        if isinstance(value, bool):
            value = "on" if value else "off"
        elif value is not None and not isinstance(value, str):
            value = str(value)

        item: dict[str, Any] = {
            "subUuid": sub.get("subUuid"),
            "type": sub.get("type") or "readWrite",
            "sort": sub.get("sort"),
            "funcCommand": "set",
            "value": value,
        }
        if sub.get("option1"):
            item["option1"] = sub["option1"]
        if sub.get("option2"):
            item["option2"] = sub["option2"]
        if sub.get("precision") is not None:
            item["precision"] = sub["precision"]
        sub_payload.append(item)

    return {
        "commands": {
            "cgpCommand": [
                {
                    "gatewayNo": gateway_no,
                    "cgp": {
                        "command": "set",
                        "object": {
                            "rootUuid": device.get("rootUuid"),
                            "rootDevice": device.get("rootDevice"),
                            "nickname": device.get("nickname"),
                            "subDevice": sub_payload,
                        },
                    },
                }
            ]
        }
    }


# ---------------------------------------------------------------------------
# Async client
# ---------------------------------------------------------------------------


class CommaxRuvieApi:
    """Minimal async client for the Ruvie cloud REST API."""

    def __init__(
        self,
        username: str,
        password: str,
        *,
        api_base: str = DEFAULT_API_BASE,
        auth_url: str = DEFAULT_AUTH_URL,
        device_uuid: str | None = None,
        session: Any = None,
        timeout: float = 15.0,
        app_version: str = APP_VERSION,
        client_id: str = CLIENT_ID,
        client_secret: str = CLIENT_SECRET,
    ) -> None:
        self.username = username
        self._password = password
        self.api_base = (api_base or DEFAULT_API_BASE).rstrip("/")
        self.auth_url = auth_url or DEFAULT_AUTH_URL
        self.device_uuid = device_uuid or f"commax-ha-{uuid.uuid4().hex}"
        self._session = session
        self._owns_session = False
        self._timeout = timeout
        self._app_version = app_version
        self._client_id = client_id
        self._client_secret = client_secret

        self._token: str | None = None
        self.gateway_no: str | None = None
        self.gateways: list[dict[str, Any]] = []
        self.resource_no: str | None = None
        self.server_iot: dict[str, Any] | None = None

    # -- state -------------------------------------------------------------

    @property
    def token(self) -> str | None:
        """Current access token (never log this)."""
        return self._token

    @property
    def is_authenticated(self) -> bool:
        return bool(self._token)

    # -- low level ---------------------------------------------------------

    def _device_headers(self) -> dict[str, str]:
        return {
            "cmx-dvc-uuid": self.device_uuid,
            "cmx-dvc-os": DEVICE_OS,
            "cmx-app-version": self._app_version,
        }

    def _safe_text(self, text: Any, limit: int = 200) -> str:
        """Return a short, secret-scrubbed snippet safe for logs/errors."""
        if text is None:
            return ""
        snippet = str(text)
        for secret in (self._password, self._token, self._client_secret):
            if secret:
                snippet = snippet.replace(str(secret), "***")
        snippet = " ".join(snippet.split())
        if len(snippet) > limit:
            snippet = snippet[:limit] + "…"
        return snippet

    @staticmethod
    def _error_fields(text: str) -> tuple[str | None, str | None]:
        """Best-effort extraction of (code, message) from an error body."""
        try:
            data = json.loads(text) if text and text.strip() else None
        except (ValueError, TypeError):
            return None, None
        if not isinstance(data, dict):
            return None, None
        code = None
        for key in ("code", "errorCode", "resultCode", "errCode"):
            value = data.get(key)
            if value not in (None, ""):
                code = str(value)
                break
        message = None
        for key in (
            "message",
            "msg",
            "error_description",
            "errorMessage",
            "error",
            "detail",
        ):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                message = value.strip()
                break
            if isinstance(value, dict):
                inner = value.get("message") or value.get("msg")
                if isinstance(inner, str) and inner.strip():
                    message = inner.strip()
                    break
        return code, message

    def _parse_json(self, text: str, *, context: str) -> Any:
        try:
            return json.loads(text) if text and text.strip() else {}
        except (ValueError, TypeError) as err:
            raise CommaxApiError(
                f"{context}을(를) JSON으로 읽지 못했습니다: {self._safe_text(text)}"
            ) from err

    def _network_errors(self) -> tuple[type[BaseException], ...]:
        errors: tuple[type[BaseException], ...] = (asyncio.TimeoutError, OSError)
        if aiohttp is not None:
            errors = errors + (aiohttp.ClientError,)
        return errors

    def _ensure_session(self) -> Any:
        if self._session is None:
            if aiohttp is None:  # pragma: no cover
                raise CommaxConnectionError("aiohttp를 사용할 수 없어 요청을 보낼 수 없습니다.")
            self._session = aiohttp.ClientSession()
            self._owns_session = True
        return self._session

    async def async_close(self) -> None:
        """Close the session only when this client created it itself."""
        if self._owns_session and self._session is not None:
            await self._session.close()
            self._session = None
            self._owns_session = False

    async def _request_raw(self, method: str, url: str, **kwargs: Any) -> tuple[int, str]:
        session = self._ensure_session()
        if aiohttp is not None:
            kwargs.setdefault("timeout", aiohttp.ClientTimeout(total=self._timeout))
        try:
            async with session.request(method, url, **kwargs) as response:
                status = int(response.status)
                text = await response.text()
                return status, text
        except self._network_errors() as err:
            raise CommaxConnectionError(
                f"서버에 연결하지 못했습니다 ({type(err).__name__}): {self._safe_text(err)}"
            ) from err

    # -- auth --------------------------------------------------------------

    async def authenticate(self) -> dict[str, Any]:
        """OAuth login. Sets self._token (and records resourceNo/server.iot)."""
        params = {
            "client_id": self._client_id,
            "client_secret": self._client_secret,
            "grant_type": "password",
            "username": self.username,
            "password": self._password,
        }
        status, text = await self._request_raw(
            "GET",
            self.auth_url,
            params=params,
            headers=self._device_headers(),
        )

        if status >= 400:
            code, message = self._error_fields(text)
            detail = f"HTTP {status}"
            if code:
                detail += f", {code}"
            if message:
                detail += f": {self._safe_text(message)}"
            raise CommaxAuthError(
                f"로그인에 실패했습니다 ({detail})",
                status=status,
                code=code,
                body=self._safe_text(text),
            )

        data = self._parse_json(text, context="로그인 응답")
        if not isinstance(data, dict):
            raise CommaxAuthError(
                "로그인 응답 형식이 올바르지 않습니다.",
                status=status,
                body=self._safe_text(text),
            )

        token = data.get("access_token")
        if not token:
            raise CommaxAuthError(
                f"로그인 응답에 access_token이 없습니다: {self._safe_text(text)}",
                status=status,
                body=self._safe_text(text),
            )

        self._token = str(token)

        user = data.get("user")
        if isinstance(user, dict) and user.get("resourceNo") is not None:
            self.resource_no = str(user.get("resourceNo"))

        server = data.get("server")
        iot = server.get("iot") if isinstance(server, dict) else None
        if isinstance(iot, dict) and iot.get("ip"):
            # Recorded for diagnostics only; requests stay on the configured api_base.
            self.server_iot = {"ip": str(iot.get("ip")), "port": iot.get("port")}

        _LOGGER.debug("COMMAX 로그인 성공 (토큰/비밀번호는 기록하지 않음)")
        return data

    # -- authorized request with a single 401 retry ------------------------

    async def _authorized_json(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        if not self._token:
            await self.authenticate()

        url = f"{self.api_base}{path}"

        for attempt in (0, 1):
            headers: dict[str, str] = {
                "Authorization": f"Bearer {self._token}",
                "Accept": "application/json",
            }
            kwargs: dict[str, Any] = {"headers": headers}
            if json_body is not None:
                headers["Content-Type"] = "application/json"
                kwargs["data"] = json.dumps(json_body)

            status, text = await self._request_raw(method, url, **kwargs)

            if status == 401 and attempt == 0:
                _LOGGER.debug("COMMAX 토큰 만료(HTTP 401) — 재로그인 후 1회 재시도합니다")
                self._token = None
                await self.authenticate()
                continue

            if status == 401:
                raise CommaxAuthError(
                    "인증이 거부되었습니다. 재로그인 후에도 HTTP 401이 반환되었습니다.",
                    status=401,
                    body=self._safe_text(text),
                )

            if status >= 400:
                code, message = self._error_fields(text)
                detail = f"HTTP {status}"
                if code:
                    detail += f", {code}"
                if message:
                    detail += f": {self._safe_text(message)}"
                raise CommaxApiError(
                    f"API 요청에 실패했습니다 ({detail})",
                    status=status,
                    code=code,
                    body=self._safe_text(text),
                )

            return self._parse_json(text, context="API 응답")

        # The loop always returns or raises; this is unreachable defensively.
        raise CommaxAuthError("인증 처리에 실패했습니다.", status=401)

    # -- public API --------------------------------------------------------

    async def get_gateways(self) -> list[dict[str, Any]]:
        """Fetch gateways and remember the first gatewayNo."""
        if not self._token:
            await self.authenticate()
        payload = await self._authorized_json("GET", "/v1/gateways")
        gateways = parse_gateway_list(payload)
        if not gateways:
            raise CommaxNoGatewayError("이 계정에 연결된 게이트웨이를 찾지 못했습니다.")
        gateway_no = gateways[0].get("gatewayNo")
        if gateway_no is None or str(gateway_no).strip() == "":
            raise CommaxNoGatewayError("게이트웨이 응답에 gatewayNo가 없습니다.")
        self.gateways = gateways
        self.gateway_no = str(gateway_no)
        return gateways

    async def async_ensure_auth(self) -> None:
        """Make sure we have a token and a gateway number before API calls."""
        if not self._token:
            await self.authenticate()
        if not self.gateway_no:
            await self.get_gateways()

    async def list_devices(self) -> list[dict[str, Any]]:
        """List every device on every gateway; hidden ones are flagged, not dropped."""
        await self.async_ensure_auth()
        numbers: list[str] = []
        for gw in self.gateways or [{"gatewayNo": self.gateway_no}]:
            number = str(gw.get("gatewayNo") or "").strip()
            if number and number not in numbers:
                numbers.append(number)

        result: list[dict[str, Any]] = []
        for number in numbers:
            gateway = quote(number, safe="")
            payload = await self._authorized_json("GET", f"/v1/gateways/{gateway}")
            for raw in extract_devices(payload):
                device = normalize_device(raw)
                device["gatewayNo"] = number
                result.append(device)
        return result

    async def send_command(
        self,
        device: dict[str, Any],
        subdevices: list[dict[str, Any]],
    ) -> Any:
        """Send a "set" command for one or more subDevices of a device."""
        if not subdevices:
            raise CommaxApiError("전송할 명령 값이 없습니다.")
        await self.async_ensure_auth()
        payload = build_command_payload(
            device.get("gatewayNo") or self.gateway_no, device, subdevices
        )
        _LOGGER.debug(
            "COMMAX 명령 전송: rootDevice=%s nickname=%s sorts=%s",
            device.get("rootDevice"),
            device.get("nickname"),
            [sub.get("sort") for sub in subdevices],
        )
        return await self._authorized_json("POST", "/v1/command", json_body=payload)
