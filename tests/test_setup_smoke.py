"""End-to-end smoke test for the whole COMMAX IP Home IoT integration.

Runs against the tiny Home Assistant stubs in ``tests/ha_stub.py``:

    async_setup_entry
      -> coordinator.async_config_entry_first_refresh()   (login, gateways, devices)
      -> climate / switch / fan / sensor platform async_setup_entry
      -> entity commands (turn_on / turn_off / set_temperature / set_hvac_mode /
         set_percentage / set_preset_mode)
      -> delayed refresh callback
      -> diagnostics
      -> unload
      -> config flow login check + options flow

The Ruvie cloud server is replaced by an in-memory fake aiohttp session, so no
Home Assistant installation and no network access are needed.

Run: python3 -m unittest discover -s tests -v   (from the repository root)
"""

from __future__ import annotations

import asyncio
import importlib
import json
import sys
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

import ha_stub  # noqa: E402

pkg = ha_stub.import_integration()

const = importlib.import_module(f"{ha_stub.PACKAGE}.const")
diagnostics_mod = importlib.import_module(f"{ha_stub.PACKAGE}.diagnostics")
config_flow_mod = importlib.import_module(f"{ha_stub.PACKAGE}.config_flow")

HVACMode = ha_stub.HVACMode
HomeAssistantError = ha_stub.HomeAssistantError


def make_entry(**data_overrides):
    data = {
        const.CONF_USERNAME: "test-user",
        const.CONF_PASSWORD: "test-password",
        const.CONF_UPDATE_INTERVAL: 30,
        const.CONF_API_BASE: const.DEFAULT_API_BASE,
        const.CONF_DEVICE_UUID: "commax-ha-test-device",
    }
    data.update(data_overrides)
    return ha_stub.ConfigEntry(
        entry_id="entry-smoke",
        data=data,
        title="COMMAX IPHomeIoT (test-user)",
    )


def entity_by_name(entities, name):
    for entity in entities:
        if entity.device_info and entity.device_info.get("name") == name:
            return entity
    raise AssertionError(f"entity for device {name!r} not found")


class IntegrationSmokeTest(unittest.TestCase):
    maxDiff = None

    # -- helpers -----------------------------------------------------------

    def setUp(self):
        self.hass = ha_stub.HomeAssistant()
        self.session = ha_stub.FakeSession(
            [
                ha_stub.auth_response("tok-smoke"),
                ha_stub.gateways_response("gw-smoke"),
                ha_stub.devices_response(gateway_no="gw-smoke"),
            ]
        )
        self.hass.clientsession = self.session
        self.entry = make_entry()

    def queue_commands(self, count: int = 30):
        self.session.queue(*[ha_stub.command_ok_response() for _ in range(count)])

    def run_setup(self):
        ok = asyncio.run(pkg.async_setup_entry(self.hass, self.entry))
        self.assertTrue(ok)
        stored = self.hass.data[const.DOMAIN][self.entry.entry_id]
        return stored["coordinator"], stored["api"]

    def post_calls(self):
        return [
            call
            for call in self.session.calls
            if call["method"] == "POST"
        ]

    def last_command(self):
        """Return (gatewayNo, command object, first subDevice) of the last POST."""
        call = self.post_calls()[-1]
        self.assertEqual(call["url"], f"{const.DEFAULT_API_BASE}/v1/command")
        self.assertEqual(
            call["kwargs"]["headers"]["Authorization"], "Bearer tok-smoke"
        )
        body = json.loads(call["kwargs"]["data"])
        cgp_command = body["commands"]["cgpCommand"]
        self.assertEqual(len(cgp_command), 1)
        cgp = cgp_command[0]
        obj = cgp["cgp"]["object"]
        subs = obj["subDevice"]
        self.assertEqual(len(subs), 1)
        return cgp["gatewayNo"], obj, subs[0]

    def assertLastCommand(self, root_uuid, sort, value):
        gateway_no, obj, sub = self.last_command()
        self.assertEqual(gateway_no, "gw-smoke")
        self.assertEqual(obj["rootUuid"], root_uuid)
        self.assertEqual(sub["sort"], sort)
        self.assertEqual(sub["value"], value)
        self.assertEqual(sub["funcCommand"], "set")

    # -- 1. setup + coordinator refresh + all platforms ---------------------

    def test_setup_loads_every_platform_and_entity(self):
        with self.assertLogs("custom_components.commax_ipiot", level="INFO") as logs:
            coordinator, api = self.run_setup()

        # Setup order: OAuth login -> gateway list -> device list.
        self.assertEqual(len(self.session.calls), 3)
        auth_call, gw_call, dev_call = self.session.calls
        self.assertEqual(auth_call["method"], "GET")
        self.assertEqual(auth_call["url"], const.DEFAULT_AUTH_URL)
        self.assertEqual(auth_call["kwargs"]["params"]["username"], "test-user")
        self.assertEqual(auth_call["kwargs"]["params"]["password"], "test-password")
        self.assertEqual(auth_call["kwargs"]["headers"]["cmx-app-version"], const.APP_VERSION)
        self.assertEqual(auth_call["kwargs"]["headers"]["cmx-dvc-uuid"], "commax-ha-test-device")
        self.assertEqual(gw_call["url"], f"{const.DEFAULT_API_BASE}/v1/gateways")
        self.assertEqual(gw_call["kwargs"]["headers"]["Authorization"], "Bearer tok-smoke")
        self.assertEqual(
            dev_call["url"], f"{const.DEFAULT_API_BASE}/v1/gateways/gw-smoke"
        )

        # Coordinator first refresh actually produced data.
        self.assertTrue(coordinator.last_update_success)
        self.assertEqual(api.gateway_no, "gw-smoke")
        self.assertEqual(api.token, "tok-smoke")
        self.assertEqual(
            set(coordinator.devices),
            {
                "uuid-boiler",
                "uuid-light",
                "uuid-gas",
                "uuid-fan",
                "uuid-meter",
                "uuid-env",
                "uuid-unknown",
                "uuid-hidden",
            },
        )
        self.assertTrue(coordinator.devices["uuid-hidden"]["hidden"])
        self.assertEqual(coordinator.data["gateway_no"], "gw-smoke")
        self.assertEqual(
            coordinator.data["server_iot"], {"ip": "api.ruvie.co.kr", "port": 4100}
        )

        # Every platform ran its setup without AttributeError / TypeError.
        self.assertEqual(
            self.hass.config_entries.forwarded, ["climate", "switch", "fan", "sensor"]
        )
        entities = self.hass.config_entries.platform_entities
        self.assertEqual(len(entities["climate"]), 1)
        self.assertEqual(len(entities["switch"]), 3)  # gas lock, light, hidden light
        self.assertEqual(len(entities["fan"]), 1)
        self.assertEqual(len(entities["sensor"]), 5)

        # Unknown device was reported, not crashed on.
        self.assertTrue(
            any("알 수 없는 기기 구조라 건너뜁니다" in line for line in logs.output),
            logs.output,
        )
        self.assertTrue(
            any("COMMAX IP Home IoT 기기 8개를 불러왔습니다" in line for line in logs.output),
            logs.output,
        )

        # Entity metadata is populated and all are available.
        all_entities = [e for items in entities.values() for e in items]
        for entity in all_entities:
            self.assertTrue(entity.available, entity)
            self.assertTrue(entity.unique_id and entity.unique_id.startswith("commax_ipiot_"))
            self.assertIs(entity.hass, self.hass)
            self.assertIsNotNone(entity.device_info)
            self.assertEqual(entity.device_info["manufacturer"], "Commax")

        # --- climate entity
        climate = entities["climate"][0]
        self.assertEqual(climate.device_info["name"], "보일러")
        self.assertEqual(climate.device_info["model"], "thermostat")
        self.assertEqual(climate.current_temperature, 23.5)
        self.assertEqual(climate.target_temperature, 24.0)
        self.assertEqual(climate.hvac_mode, HVACMode.HEAT)
        self.assertTrue(
            climate.supported_features & ha_stub.ClimateEntityFeature.TARGET_TEMPERATURE
        )
        self.assertTrue(
            climate.supported_features & ha_stub.ClimateEntityFeature.TURN_ON
        )

        # --- switch entities (light switch + lock-only gas valve)
        light = entity_by_name(entities["switch"], "거실등")
        gas = entity_by_name(entities["switch"], "가스밸브")
        self.assertFalse(light.is_on)
        self.assertEqual(light.icon, "mdi:lightbulb-group")
        self.assertFalse(gas.is_on)
        self.assertEqual(gas.extra_state_attributes, {"lock_only": True})

        # --- fan entity
        fan = entities["fan"][0]
        self.assertEqual(fan.device_info["name"], "환기시스템")
        self.assertTrue(fan.is_on)
        self.assertEqual(fan.percentage, 33)
        self.assertEqual(fan.preset_mode, "auto")
        self.assertEqual(
            list(fan.preset_modes), ["auto", "bypass", "manual"]
        )
        self.assertEqual(fan.speed_count, 3)

        # --- sensor entities: boiler airTemperature is not duplicated
        sensors = {s.name: s for s in entities["sensor"]}
        self.assertEqual(
            set(sensors),
            {"전력", "가스", "이산화탄소", "습도", "초미세먼지 PM2.5"},
        )
        self.assertNotIn("실내온도", sensors)
        self.assertEqual(sensors["전력"].native_value, 1234.5)
        self.assertEqual(sensors["가스"].native_value, 12.3)
        self.assertEqual(sensors["이산화탄소"].native_value, 650.0)
        self.assertEqual(sensors["습도"].native_value, 45.0)
        self.assertEqual(sensors["초미세먼지 PM2.5"].native_value, 12.0)
        self.assertEqual(sensors["전력"].native_unit_of_measurement, "W")
        self.assertEqual(sensors["전력"].device_class, ha_stub.SensorDeviceClass.POWER)
        self.assertEqual(
            sensors["가스"].state_class, ha_stub.SensorStateClass.TOTAL_INCREASING
        )

    # -- 2. entity commands -------------------------------------------------

    def test_entity_commands_send_expected_cloud_commands(self):
        coordinator, _api = self.run_setup()
        self.queue_commands()
        entities = self.hass.config_entries.platform_entities

        # ---------- climate: set_temperature / set_hvac_mode / turn_on / turn_off
        climate = entities["climate"][0]

        asyncio.run(climate.async_set_temperature(temperature=26.4))
        self.assertLastCommand("uuid-boiler", "thermostatSetpoint", "26")
        self.assertEqual(climate.target_temperature, 26.0)

        asyncio.run(climate.async_set_temperature(temperature=99))
        self.assertLastCommand("uuid-boiler", "thermostatSetpoint", "40")

        asyncio.run(climate.async_set_hvac_mode(HVACMode.OFF))
        self.assertLastCommand("uuid-boiler", "thermostatMode", "off")
        self.assertEqual(climate.hvac_mode, HVACMode.OFF)

        asyncio.run(climate.async_set_hvac_mode(HVACMode.HEAT))
        self.assertLastCommand("uuid-boiler", "thermostatMode", "heat")
        self.assertEqual(climate.hvac_mode, HVACMode.HEAT)

        asyncio.run(climate.async_turn_off())
        self.assertLastCommand("uuid-boiler", "thermostatMode", "off")

        asyncio.run(climate.async_turn_on())
        self.assertLastCommand("uuid-boiler", "thermostatMode", "heat")
        self.assertEqual(climate.hvac_mode, HVACMode.HEAT)

        calls_before = len(self.session.calls)
        with self.assertRaises(HomeAssistantError):
            asyncio.run(climate.async_set_hvac_mode(HVACMode.COOL))
        self.assertEqual(len(self.session.calls), calls_before)

        # ---------- switch: turn_on / turn_off
        light = entity_by_name(entities["switch"], "거실등")

        asyncio.run(light.async_turn_on())
        self.assertLastCommand("uuid-light", "switchBinary", "on")
        self.assertTrue(light.is_on)

        asyncio.run(light.async_turn_off())
        self.assertLastCommand("uuid-light", "switchBinary", "off")
        self.assertFalse(light.is_on)

        # ---------- gas valve: lock only
        gas = entity_by_name(entities["switch"], "가스밸브")

        asyncio.run(gas.async_turn_off())
        self.assertLastCommand("uuid-gas", "gasLock", "lock")
        self.assertFalse(gas.is_on)

        calls_before = len(self.session.calls)
        with self.assertRaises(HomeAssistantError):
            asyncio.run(gas.async_turn_on())
        self.assertEqual(len(self.session.calls), calls_before)

        # ---------- fan: turn_on / turn_off / set_percentage / preset
        fan = entities["fan"][0]

        asyncio.run(fan.async_turn_off())
        self.assertLastCommand("uuid-fan", "switchBinary", "off")
        self.assertFalse(fan.is_on)
        self.assertEqual(fan.percentage, 0)

        # turn_on with percentage: powers on (switchBinary on) then sets speed.
        asyncio.run(fan.async_turn_on(percentage=60))
        self.assertEqual(fan.is_on, True)
        self.assertEqual(fan.percentage, 67)
        on_call, speed_call = self.post_calls()[-2:]
        on_sub = json.loads(on_call["kwargs"]["data"])["commands"]["cgpCommand"][0]["cgp"]["object"]["subDevice"][0]
        speed_sub = json.loads(speed_call["kwargs"]["data"])["commands"]["cgpCommand"][0]["cgp"]["object"]["subDevice"][0]
        self.assertEqual((on_sub["sort"], on_sub["value"]), ("switchBinary", "on"))
        self.assertEqual((speed_sub["sort"], speed_sub["value"]), ("fanSpeed", "medium"))

        asyncio.run(fan.async_set_percentage(100))
        self.assertLastCommand("uuid-fan", "fanSpeed", "high")
        self.assertEqual(fan.percentage, 100)

        asyncio.run(fan.async_set_percentage(1))
        # 1% snaps to the lowest speed ("low", 33%).
        self.assertLastCommand("uuid-fan", "fanSpeed", "low")
        self.assertEqual(fan.percentage, 33)

        asyncio.run(fan.async_set_preset_mode("bypass"))
        self.assertLastCommand("uuid-fan", "modeBinary", "bypass")
        self.assertEqual(fan.preset_mode, "bypass")

        calls_before = len(self.session.calls)
        with self.assertRaises(HomeAssistantError):
            asyncio.run(fan.async_set_preset_mode("turbo"))
        self.assertEqual(len(self.session.calls), calls_before)

        # set_percentage(0) turns the fan off through switchBinary.
        asyncio.run(fan.async_set_percentage(0))
        self.assertLastCommand("uuid-fan", "switchBinary", "off")
        self.assertFalse(fan.is_on)

        # async_turn_on without arguments powers the switchBinary channel on.
        asyncio.run(fan.async_turn_on())
        self.assertLastCommand("uuid-fan", "switchBinary", "on")
        self.assertTrue(fan.is_on)

        # Every POST went to /v1/command with the gateway number and current token.
        posts = self.post_calls()
        self.assertEqual(len(posts), 17)
        for call in posts:
            self.assertEqual(call["url"], f"{const.DEFAULT_API_BASE}/v1/command")
            self.assertEqual(
                call["kwargs"]["headers"]["Authorization"], "Bearer tok-smoke"
            )
            body = json.loads(call["kwargs"]["data"])
            self.assertEqual(
                body["commands"]["cgpCommand"][0]["gatewayNo"], "gw-smoke"
            )

        # Each successful set scheduled the 2-second delayed refresh.
        self.assertEqual(len(self.hass.scheduled), len(posts))
        for delay, _action in self.hass.scheduled:
            self.assertEqual(delay, 2)

    def test_delayed_refresh_callback_refreshes_coordinator(self):
        coordinator, _api = self.run_setup()
        self.queue_commands(1)
        light = entity_by_name(
            self.hass.config_entries.platform_entities["switch"], "거실등"
        )
        asyncio.run(light.async_turn_on())

        self.assertEqual(len(self.hass.scheduled), 1)
        delay, action = self.hass.scheduled[-1]
        self.assertEqual(delay, 2)

        # The follow-up poll gets a fresh device snapshot from the cloud.
        refreshed_light = {
            "rootUuid": "uuid-light",
            "rootDevice": "switch",
            "nickname": "거실등",
            "visible": "true",
            "subDevice": [
                ha_stub.sub("sub-light-power", "switchBinary", "on")
            ],
        }
        self.session.queue(
            ha_stub.devices_response(
                devices=[refreshed_light], gateway_no="gw-smoke"
            )
        )
        calls_before = len(self.session.calls)
        asyncio.run(action(None))

        self.assertEqual(len(self.session.calls), calls_before + 1)
        self.assertEqual(
            self.session.calls[-1]["url"],
            f"{const.DEFAULT_API_BASE}/v1/gateways/gw-smoke",
        )
        self.assertTrue(coordinator.last_update_success)
        self.assertEqual(set(coordinator.devices), {"uuid-light"})
        self.assertTrue(light.is_on)
        self.assertEqual(refreshed_light["rootUuid"], "uuid-light")

    # -- 3. diagnostics -----------------------------------------------------

    def test_diagnostics_redacts_secrets_and_reports_structure(self):
        coordinator, _api = self.run_setup()

        diag = asyncio.run(
            diagnostics_mod.async_get_config_entry_diagnostics(self.hass, self.entry)
        )

        entry_part = diag["entry"]
        self.assertEqual(entry_part["title"], "COMMAX IPHomeIoT")
        self.assertEqual(entry_part["state"], "LOADED")
        self.assertEqual(entry_part["data"][const.CONF_PASSWORD], ha_stub.REDACTED)
        self.assertEqual(entry_part["data"][const.CONF_USERNAME], ha_stub.REDACTED)
        self.assertEqual(
            entry_part["data"][const.CONF_DEVICE_UUID], ha_stub.REDACTED
        )
        self.assertEqual(entry_part["options"], {})

        api_part = diag["api"]
        self.assertEqual(api_part["api_base"], const.DEFAULT_API_BASE)
        self.assertEqual(api_part["gateway_no"], "gw-smoke")
        self.assertEqual(
            api_part["server_iot"], {"ip": "api.ruvie.co.kr", "port": 4100}
        )
        self.assertEqual(api_part["resource_no"], "res-test")
        self.assertTrue(api_part["authenticated"])
        self.assertNotIn("token", api_part)

        self.assertTrue(diag["coordinator"]["last_update_success"])
        self.assertEqual(diag["coordinator"]["device_count"], 8)
        self.assertEqual(
            diag["coordinator"]["classified"],
            {
                "uuid-boiler": "climate",
                "uuid-hidden": "switch",
                "uuid-light": "switch",
                "uuid-gas": "lock",
                "uuid-fan": "fan",
                "uuid-meter": "sensor",
                "uuid-env": "sensor",
                "uuid-unknown": "unknown",
            },
        )
        self.assertEqual(len(diag["devices_raw"]), 8)
        self.assertEqual(
            diag["devices"]["uuid-light"]["subDevice"][0]["value"], "off"
        )

        serialized = json.dumps(diag, ensure_ascii=False)
        self.assertNotIn("test-password", serialized)
        self.assertNotIn("tok-smoke", serialized)
        self.assertNotIn("access_token", serialized)

    def test_diagnostics_survive_missing_entry_data(self):
        diag = asyncio.run(
            diagnostics_mod.async_get_config_entry_diagnostics(self.hass, self.entry)
        )
        self.assertIsNone(diag["api"]["gateway_no"])
        self.assertFalse(diag["api"]["authenticated"])
        self.assertEqual(diag["coordinator"]["device_count"], 0)
        self.assertEqual(diag["devices_raw"], [])

    # -- 4. failure path & unload -------------------------------------------

    def test_setup_fails_cleanly_when_login_is_rejected(self):
        self.session = ha_stub.FakeSession(
            [(401, {"code": "E1001", "message": "invalid credentials"})]
        )
        self.hass.clientsession = self.session

        with self.assertRaises(ha_stub.ConfigEntryNotReady) as ctx:
            asyncio.run(pkg.async_setup_entry(self.hass, self.entry))

        self.assertIn("로그인에 실패했습니다", str(ctx.exception))
        self.assertNotIn(const.DOMAIN, self.hass.data)
        self.assertEqual(self.hass.config_entries.forwarded, [])
        self.assertEqual(self.hass.config_entries.platform_entities, {})

    def test_unload_removes_entry_from_hass_data(self):
        self.run_setup()
        self.assertIn(self.entry.entry_id, self.hass.data[const.DOMAIN])

        ok = asyncio.run(pkg.async_unload_entry(self.hass, self.entry))
        self.assertTrue(ok)
        self.assertNotIn(self.entry.entry_id, self.hass.data[const.DOMAIN])
        self.assertEqual(self.hass.config_entries.unloaded, [const.PLATFORMS])

    # -- 5. config flow / options flow --------------------------------------

    def test_config_flow_login_check_creates_entry(self):
        self.session = ha_stub.FakeSession(
            [
                ha_stub.auth_response("tok-flow"),
                ha_stub.gateways_response("gw-flow"),
                ha_stub.devices_response(gateway_no="gw-flow"),
            ]
        )
        self.hass.clientsession = self.session

        flow = config_flow_mod.CommaxIpHomeConfigFlow()
        flow.hass = self.hass
        result = asyncio.run(
            flow.async_step_user(
                {
                    const.CONF_USERNAME: "test-user",
                    const.CONF_PASSWORD: "test-password",
                    const.CONF_UPDATE_INTERVAL: 60,
                    const.CONF_API_BASE: const.DEFAULT_API_BASE,
                }
            )
        )

        self.assertEqual(result["type"], "create_entry")
        self.assertEqual(result["title"], "COMMAX IPHomeIoT (test-user)")
        self.assertEqual(result["data"][const.CONF_USERNAME], "test-user")
        self.assertEqual(result["data"][const.CONF_PASSWORD], "test-password")
        self.assertEqual(result["data"][const.CONF_UPDATE_INTERVAL], 60)
        self.assertEqual(result["data"][const.CONF_API_BASE], const.DEFAULT_API_BASE)
        self.assertTrue(
            result["data"][const.CONF_DEVICE_UUID].startswith("commax-ha-")
        )
        self.assertEqual([c["url"] for c in self.session.calls], [
            const.DEFAULT_AUTH_URL,
            f"{const.DEFAULT_API_BASE}/v1/gateways",
            f"{const.DEFAULT_API_BASE}/v1/gateways/gw-flow",
        ])

    def test_config_flow_reports_bad_credentials_and_bad_api_base(self):
        self.session = ha_stub.FakeSession(
            [(401, {"code": "E1001", "message": "invalid credentials"})]
        )
        self.hass.clientsession = self.session

        flow = config_flow_mod.CommaxIpHomeConfigFlow()
        flow.hass = self.hass
        result = asyncio.run(
            flow.async_step_user(
                {
                    const.CONF_USERNAME: "test-user",
                    const.CONF_PASSWORD: "wrong-password",
                }
            )
        )
        self.assertEqual(result["type"], "form")
        self.assertEqual(result["errors"], {"base": "invalid_auth"})

        flow = config_flow_mod.CommaxIpHomeConfigFlow()
        flow.hass = self.hass
        calls_before = len(self.session.calls)
        result = asyncio.run(
            flow.async_step_user(
                {
                    const.CONF_USERNAME: "test-user",
                    const.CONF_PASSWORD: "test-password",
                    const.CONF_API_BASE: "ftp://not-http",
                }
            )
        )
        self.assertEqual(result["type"], "form")
        self.assertEqual(result["errors"], {const.CONF_API_BASE: "invalid_api_base"})
        self.assertEqual(len(self.session.calls), calls_before)

    def test_options_flow_updates_interval_and_api_base(self):
        options_flow = config_flow_mod.CommaxIpHomeConfigFlow.async_get_options_flow(
            self.entry
        )
        self.assertIsInstance(options_flow, config_flow_mod.CommaxOptionsFlow)
        options_flow.config_entry = self.entry

        form = asyncio.run(options_flow.async_step_init())
        self.assertEqual(form["type"], "form")

        result = asyncio.run(
            options_flow.async_step_init(
                {
                    const.CONF_UPDATE_INTERVAL: 120,
                    const.CONF_API_BASE: const.DEFAULT_API_BASE + "/",
                }
            )
        )
        self.assertEqual(result["type"], "create_entry")
        self.assertEqual(
            result["data"],
            {
                const.CONF_UPDATE_INTERVAL: 120,
                const.CONF_API_BASE: const.DEFAULT_API_BASE,
            },
        )


if __name__ == "__main__":
    unittest.main()
