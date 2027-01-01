"""Standalone unit tests for custom_components/commax_ipiot/api.py.

No Home Assistant installation and no real network calls are required.
Run: python3 -m unittest discover -s tests -v   (from the repository root)
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
import unittest
from pathlib import Path

BUILD_DIR = Path(__file__).resolve().parents[1]
PKG_DIR = BUILD_DIR / "custom_components" / "commax_ipiot"
if str(PKG_DIR) not in sys.path:
    sys.path.insert(0, str(PKG_DIR))


def _load_module(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, PKG_DIR / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


api_mod = _load_module("commax_ipiot_api_test", "api.py")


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
    """Records every request and plays back queued (status, body) tuples."""

    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append({"method": method, "url": url, "kwargs": kwargs})
        if not self._responses:
            raise AssertionError(f"unexpected request: {method} {url}")
        response = self._responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        status, body = response
        return FakeResponse(status, body)


def auth_ok(token="tok-123"):
    return (
        200,
        {
            "access_token": token,
            "user": {"resourceNo": "res-1"},
            "server": {"iot": {"ip": "api.ruvie.co.kr", "port": 4100}},
        },
    )


def device_payload():
    return {
        "gateway": {
            "gatewayNo": "gw-1",
            "devices": {
                "object": [
                    {
                        "rootUuid": "uuid-light",
                        "rootDevice": "switch",
                        "nickname": "거실등",
                        "visible": "true",
                        "subDevice": [
                            {
                                "subUuid": "sub-light-1",
                                "sort": "switchBinary",
                                "value": "on",
                                "type": "readWrite",
                            }
                        ],
                    },
                    {
                        "rootUuid": "uuid-hidden",
                        "rootDevice": "switch",
                        "nickname": "숨김기기",
                        "visible": "false",
                        "subDevice": [],
                    },
                    {
                        "rootUuid": "uuid-dose",
                        "rootDevice": "lock",
                        "nickname": "가스밸브",
                        "subDevice": [
                            {
                                "subUuid": "sub-gas-1",
                                "sort": "gasLock",
                                "value": "lock",
                            }
                        ],
                    },
                ]
            },
        }
    }


class CommaxApiTest(unittest.TestCase):
    def run_async(self, coro):
        return asyncio.run(coro)

    # -- auth ---------------------------------------------------------------

    def test_authenticate_uses_expected_url_headers_and_params(self):
        session = FakeSession([auth_ok("tok-abc")])
        api = api_mod.CommaxRuvieApi(
            "example-user", "pw-secret", device_uuid="uuid-test-1", session=session
        )

        data = self.run_async(api.authenticate())

        self.assertEqual(data["access_token"], "tok-abc")
        self.assertEqual(len(session.calls), 1)
        call = session.calls[0]
        self.assertEqual(call["method"], "GET")
        self.assertEqual(call["url"], "https://biz.ruvie.co.kr:4000/oauth/authorize")
        self.assertEqual(
            call["kwargs"]["params"],
            {
                "client_id": "APP-AND-com.commax.ipiot",
                "client_secret": "uqPDprbr0tt1SzegBIhE-a",
                "grant_type": "password",
                "username": "example-user",
                "password": "pw-secret",
            },
        )
        headers = call["kwargs"]["headers"]
        self.assertEqual(headers["cmx-dvc-uuid"], "uuid-test-1")
        self.assertEqual(headers["cmx-dvc-os"], "AND")
        self.assertEqual(headers["cmx-app-version"], "0.0.0.1")

        self.assertEqual(api.token, "tok-abc")
        self.assertTrue(api.is_authenticated)
        self.assertEqual(api.resource_no, "res-1")
        self.assertEqual(api.server_iot, {"ip": "api.ruvie.co.kr", "port": 4100})

    def test_auth_failure_message_does_not_leak_password(self):
        session = FakeSession(
            [(401, {"code": "E1001", "message": "bad password pw-topsecret"})]
        )
        api = api_mod.CommaxRuvieApi("example-user", "pw-topsecret", session=session)

        with self.assertRaises(api_mod.CommaxAuthError) as ctx:
            self.run_async(api.authenticate())

        err = ctx.exception
        self.assertEqual(err.status, 401)
        self.assertEqual(err.code, "E1001")
        message = str(err)
        self.assertIn("HTTP 401", message)
        self.assertIn("E1001", message)
        self.assertNotIn("pw-topsecret", message)
        self.assertNotIn("pw-topsecret", err.body or "")
        self.assertIsNone(api.token)

    def test_auth_invalid_json_raises_api_error(self):
        session = FakeSession([(200, "<html>not json</html>")])
        api = api_mod.CommaxRuvieApi("example-user", "pw", session=session)
        with self.assertRaises(api_mod.CommaxApiError):
            self.run_async(api.authenticate())

    def test_network_error_is_wrapped_as_connection_error(self):
        session = FakeSession([OSError("network unreachable")])
        api = api_mod.CommaxRuvieApi("example-user", "pw", session=session)
        with self.assertRaises(api_mod.CommaxConnectionError) as ctx:
            self.run_async(api.authenticate())
        self.assertIn("OSError", str(ctx.exception))

    # -- gateway parsing ----------------------------------------------------

    def test_get_gateways_parses_list_shape(self):
        session = FakeSession(
            [auth_ok(), (200, {"gateways": [{"gatewayNo": "gw-list"}]})]
        )
        api = api_mod.CommaxRuvieApi("example-user", "pw", session=session)

        gateways = self.run_async(api.get_gateways())

        self.assertEqual(gateways, [{"gatewayNo": "gw-list"}])
        self.assertEqual(api.gateway_no, "gw-list")
        call = session.calls[1]
        self.assertEqual(call["url"], "https://api.ruvie.co.kr:4100/v1/gateways")
        self.assertEqual(call["kwargs"]["headers"]["Authorization"], "Bearer tok-123")

    def test_get_gateways_parses_wrapped_shape(self):
        session = FakeSession(
            [
                auth_ok(),
                (200, {"gateways": {"gateway": [{"gatewayNo": "gw-wrapped"}]}}),
            ]
        )
        api = api_mod.CommaxRuvieApi("example-user", "pw", session=session)

        gateways = self.run_async(api.get_gateways())

        self.assertEqual(gateways, [{"gatewayNo": "gw-wrapped"}])
        self.assertEqual(api.gateway_no, "gw-wrapped")

    def test_get_gateways_parses_single_wrapped_object(self):
        session = FakeSession(
            [auth_ok(), (200, {"gateways": {"gateway": {"gatewayNo": "gw-single"}}})]
        )
        api = api_mod.CommaxRuvieApi("example-user", "pw", session=session)

        gateways = self.run_async(api.get_gateways())

        self.assertEqual(gateways, [{"gatewayNo": "gw-single"}])
        self.assertEqual(api.gateway_no, "gw-single")

    def test_get_gateways_empty_raises_no_gateway(self):
        session = FakeSession([auth_ok(), (200, {"gateways": {"gateway": []}})])
        api = api_mod.CommaxRuvieApi("example-user", "pw", session=session)
        with self.assertRaises(api_mod.CommaxNoGatewayError):
            self.run_async(api.get_gateways())

    def test_parse_gateway_list_pure_shapes(self):
        self.assertEqual(
            api_mod.parse_gateway_list({"gateways": [{"gatewayNo": "a"}]}),
            [{"gatewayNo": "a"}],
        )
        self.assertEqual(
            api_mod.parse_gateway_list(
                {"gateways": {"gateway": [{"gatewayNo": "b"}]}}
            ),
            [{"gatewayNo": "b"}],
        )
        self.assertEqual(
            api_mod.parse_gateway_list({"gateway": {"gatewayNo": "c"}}),
            [{"gatewayNo": "c"}],
        )
        self.assertEqual(api_mod.parse_gateway_list({}), [])
        self.assertEqual(api_mod.parse_gateway_list(None), [])

    # -- devices ------------------------------------------------------------

    def test_list_devices_flags_hidden_and_normalizes(self):
        session = FakeSession([(200, device_payload())])
        api = api_mod.CommaxRuvieApi("example-user", "pw", session=session)
        api._token = "test-token"
        api.gateway_no = "gw-1"

        devices = self.run_async(api.list_devices())

        self.assertEqual(
            [d["rootUuid"] for d in devices], ["uuid-light", "uuid-hidden", "uuid-dose"]
        )
        self.assertEqual([d["hidden"] for d in devices], [False, True, False])
        self.assertEqual(devices[0]["nickname"], "거실등")
        self.assertEqual(devices[0]["rootDevice"], "switch")
        self.assertEqual(devices[0]["subDevice"][0]["sort"], "switchBinary")
        # visible missing -> kept
        self.assertEqual(devices[2]["rootUuid"], "uuid-dose")
        self.assertEqual(
            session.calls[0]["url"], "https://api.ruvie.co.kr:4100/v1/gateways/gw-1"
        )
        self.assertEqual(
            session.calls[0]["kwargs"]["headers"]["Authorization"], "Bearer test-token"
        )

    def test_list_devices_full_flow_authenticates_first(self):
        session = FakeSession(
            [
                auth_ok("tok-flow"),
                (200, {"gateways": [{"gatewayNo": "gw-flow"}]}),
                (200, device_payload()),
            ]
        )
        api = api_mod.CommaxRuvieApi("example-user", "pw", session=session)

        devices = self.run_async(api.list_devices())

        self.assertEqual(len(devices), 3)
        self.assertEqual(api.gateway_no, "gw-flow")
        self.assertEqual(len(session.calls), 3)
        self.assertEqual(session.calls[2]["url"], "https://api.ruvie.co.kr:4100/v1/gateways/gw-flow")
        self.assertEqual(
            session.calls[2]["kwargs"]["headers"]["Authorization"], "Bearer tok-flow"
        )

    def test_list_devices_reads_every_gateway(self):
        session = FakeSession(
            [
                auth_ok("tok-flow"),
                (200, {"gateways": [{"gatewayNo": "gw-a"}, {"gatewayNo": "gw-b"}]}),
                (200, device_payload()),
                (200, device_payload()),
            ]
        )
        api = api_mod.CommaxRuvieApi("example-user", "pw", session=session)

        devices = self.run_async(api.list_devices())

        self.assertEqual([d["gatewayNo"] for d in devices], ["gw-a"] * 3 + ["gw-b"] * 3)

    def test_filter_visible_handles_boolean_and_junk(self):
        devices = api_mod.filter_visible_devices(
            [
                {"rootUuid": "a", "visible": False},
                {"rootUuid": "b", "visible": "TRUE"},
                {"rootUuid": "c"},
                "not-a-dict",
            ]
        )
        self.assertEqual([d["rootUuid"] for d in devices], ["b", "c"])

    def test_normalize_device_survives_odd_shapes(self):
        normalized = api_mod.normalize_device(
            {"rootUuid": "u1", "rootDevice": "mystery", "subDevice": None}
        )
        self.assertEqual(normalized["nickname"], "mystery")
        self.assertEqual(normalized["subDevice"], [])

    # -- command payload ----------------------------------------------------

    def test_send_command_builds_expected_payload(self):
        session = FakeSession([(200, {"result": "ok"})])
        api = api_mod.CommaxRuvieApi("example-user", "pw", session=session)
        api._token = "test-token"
        api.gateway_no = "gw-123"

        device = {
            "rootUuid": "uuid-1",
            "rootDevice": "thermostat",
            "nickname": "보일러",
            "subDevice": [
                {
                    "subUuid": "sub-1",
                    "sort": "thermostatSetpoint",
                    "value": "20",
                    "type": "readWrite",
                    "option1": "opt1",
                    "option2": "opt2",
                    "precision": "0",
                }
            ],
        }

        result = self.run_async(
            api.send_command(
                device,
                [
                    {
                        "subUuid": "sub-1",
                        "sort": "thermostatSetpoint",
                        "value": 24,
                        "type": "readWrite",
                        "option1": "opt1",
                        "option2": "opt2",
                        "precision": "0",
                    },
                    {"subUuid": "sub-2", "sort": "thermostatMode", "value": "heat"},
                ],
            )
        )
        self.assertEqual(result, {"result": "ok"})

        call = session.calls[0]
        self.assertEqual(call["method"], "POST")
        self.assertEqual(call["url"], "https://api.ruvie.co.kr:4100/v1/command")
        headers = call["kwargs"]["headers"]
        self.assertEqual(headers["Authorization"], "Bearer test-token")
        self.assertEqual(headers["Content-Type"], "application/json")

        body = json.loads(call["kwargs"]["data"])
        cgp = body["commands"]["cgpCommand"][0]
        self.assertEqual(cgp["gatewayNo"], "gw-123")
        self.assertEqual(cgp["cgp"]["command"], "set")
        obj = cgp["cgp"]["object"]
        self.assertEqual(obj["rootUuid"], "uuid-1")
        self.assertEqual(obj["rootDevice"], "thermostat")
        self.assertEqual(obj["nickname"], "보일러")
        self.assertEqual(len(obj["subDevice"]), 2)

        first = obj["subDevice"][0]
        self.assertEqual(first["subUuid"], "sub-1")
        self.assertEqual(first["sort"], "thermostatSetpoint")
        self.assertEqual(first["funcCommand"], "set")
        self.assertEqual(first["value"], "24")
        self.assertEqual(first["type"], "readWrite")
        self.assertEqual(first["option1"], "opt1")
        self.assertEqual(first["option2"], "opt2")
        self.assertEqual(first["precision"], "0")

        second = obj["subDevice"][1]
        self.assertEqual(second["subUuid"], "sub-2")
        self.assertEqual(second["value"], "heat")
        self.assertEqual(second["type"], "readWrite")  # default when missing
        self.assertNotIn("option1", second)
        self.assertNotIn("option2", second)
        self.assertNotIn("precision", second)

    def test_send_command_without_subdevices_raises(self):
        session = FakeSession([])
        api = api_mod.CommaxRuvieApi("example-user", "pw", session=session)
        api._token = "t"
        api.gateway_no = "gw-1"
        with self.assertRaises(api_mod.CommaxApiError):
            self.run_async(api.send_command({"rootUuid": "u"}, []))

    # -- 401 re-auth --------------------------------------------------------

    def test_401_triggers_reauth_and_retries_list_devices(self):
        session = FakeSession(
            [
                (401, {"message": "token expired"}),
                auth_ok("new-token"),
                (200, device_payload()),
            ]
        )
        api = api_mod.CommaxRuvieApi("example-user", "pw", session=session)
        api._token = "expired-token"
        api.gateway_no = "gw-1"

        devices = self.run_async(api.list_devices())

        self.assertEqual(len(devices), 3)
        self.assertEqual(api.token, "new-token")
        self.assertEqual(len(session.calls), 3)
        self.assertEqual(
            session.calls[0]["kwargs"]["headers"]["Authorization"], "Bearer expired-token"
        )
        self.assertEqual(
            session.calls[1]["url"], "https://biz.ruvie.co.kr:4000/oauth/authorize"
        )
        self.assertEqual(
            session.calls[2]["kwargs"]["headers"]["Authorization"], "Bearer new-token"
        )
        self.assertEqual(
            session.calls[2]["url"], "https://api.ruvie.co.kr:4100/v1/gateways/gw-1"
        )

    def test_401_twice_raises_auth_error_without_looping(self):
        session = FakeSession(
            [
                (401, {"message": "expired"}),
                auth_ok("still-bad"),
                (401, {"message": "still unauthorized"}),
            ]
        )
        api = api_mod.CommaxRuvieApi("example-user", "pw", session=session)
        api._token = "expired-token"
        api.gateway_no = "gw-1"

        with self.assertRaises(api_mod.CommaxAuthError) as ctx:
            self.run_async(api.list_devices())
        self.assertEqual(ctx.exception.status, 401)
        self.assertEqual(len(session.calls), 3)

    def test_send_command_401_reauthenticates_and_retries_post(self):
        session = FakeSession(
            [
                (401, {"message": "expired"}),
                auth_ok("fresh-token"),
                (200, {"result": "ok"}),
            ]
        )
        api = api_mod.CommaxRuvieApi("example-user", "pw", session=session)
        api._token = "expired-token"
        api.gateway_no = "gw-1"
        device = {"rootUuid": "uuid-1", "rootDevice": "switch", "nickname": "조명"}

        result = self.run_async(
            api.send_command(
                device, [{"subUuid": "s1", "sort": "switchBinary", "value": "off"}]
            )
        )

        self.assertEqual(result, {"result": "ok"})
        self.assertEqual(api.token, "fresh-token")
        self.assertEqual(len(session.calls), 3)
        retry = session.calls[2]
        self.assertEqual(retry["method"], "POST")
        self.assertEqual(retry["url"], "https://api.ruvie.co.kr:4100/v1/command")
        self.assertEqual(
            retry["kwargs"]["headers"]["Authorization"], "Bearer fresh-token"
        )
        body = json.loads(retry["kwargs"]["data"])
        self.assertEqual(
            body["commands"]["cgpCommand"][0]["cgp"]["object"]["subDevice"][0]["value"],
            "off",
        )

    def test_server_error_includes_status_and_code_but_no_token(self):
        session = FakeSession(
            [(500, {"code": "E5000", "message": "server exploded tok-secret"})]
        )
        api = api_mod.CommaxRuvieApi("example-user", "pw", session=session)
        api._token = "tok-secret"
        api.gateway_no = "gw-1"

        with self.assertRaises(api_mod.CommaxApiError) as ctx:
            self.run_async(api.list_devices())

        err = ctx.exception
        self.assertEqual(err.status, 500)
        self.assertEqual(err.code, "E5000")
        self.assertIn("HTTP 500", str(err))
        self.assertNotIn("tok-secret", str(err))


if __name__ == "__main__":
    unittest.main()
