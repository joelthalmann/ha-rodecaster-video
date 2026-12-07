"""Home Assistant tests: PYTHONPATH=. pytest"""
import asyncio
from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er

from custom_components.rodecaster_video.client import DeviceInfo
from custom_components.rodecaster_video.config_flow import MANUAL
from custom_components.rodecaster_video.const import DOMAIN
from custom_components.rodecaster_video.osc import encode_message, frame

FLOW = "custom_components.rodecaster_video.config_flow"


async def _start_device():
    clients = []

    async def handle(reader, writer):
        clients.append(writer)
        while await reader.read(4096):
            pass

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1], clients


async def _wait(pred, timeout=3):
    for _ in range(int(timeout / 0.05)):
        if pred():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("timeout")


def _dev(port_unused=None, serial="SER123", host="127.0.0.1"):
    return DeviceInfo("RCV-SER123", serial, "1.4.0", 0, host)


async def test_manual_flow_and_states(hass, socket_enabled):
    """No device found by broadcast -> manual form -> entities follow device."""
    server, port, clients = await _start_device()

    with patch(f"{FLOW}.async_discover_devices", return_value=[]):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "manual"

    with patch(f"{FLOW}.async_discover_info", return_value=_dev()):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"host": "127.0.0.1", "port": port, "name": "RØDECaster Video"}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY, result
    entry = result["result"]
    assert entry.unique_id == "SER123"
    await hass.async_block_till_done()
    assert entry.data["base_id"] == "SER123"

    rec = "binary_sensor.rodecaster_video_recording"
    online = "binary_sensor.rodecaster_video_online"
    on_air = "binary_sensor.rodecaster_video_on_air"
    await _wait(lambda: hass.states.get(online).state == "on")
    assert hass.states.get(rec).state == "off"

    await _wait(lambda: len(clients) >= 1)
    clients[-1].write(frame(encode_message("/show/record", 1)))
    await clients[-1].drain()
    await _wait(lambda: hass.states.get(rec).state == "on")
    assert hass.states.get(on_air).state == "on"

    clients[-1].close()
    server.close()
    await _wait(lambda: hass.states.get(online).state == "off")
    assert hass.states.get(rec).state == "off"

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_pick_discovered_device(hass, socket_enabled):
    """Broadcast finds a device -> dropdown -> entry created from that device."""
    server, port, _ = await _start_device()
    found = [_dev()]
    with patch(f"{FLOW}.async_discover_devices", return_value=found):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
    assert result["step_id"] == "user"
    schema_keys = [str(k) for k in result["data_schema"].schema]
    assert schema_keys == ["device"]

    with patch(f"{FLOW}.DEFAULT_PORT", port):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"device": "127.0.0.1"}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY, result
    assert result["data"]["serial"] == "SER123"
    await hass.async_block_till_done()

    # Second setup: the device is already configured -> straight to manual.
    with patch(f"{FLOW}.async_discover_devices", return_value=found):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
    assert result["step_id"] == "manual"
    server.close()
    assert await hass.config_entries.async_unload(hass.config_entries.async_entries(DOMAIN)[0].entry_id)
    await hass.async_block_till_done()


async def test_reconfigure_keeps_entity_ids(hass, socket_enabled):
    """Reconfigure to another device keeps entity ids (automations keep working)."""
    server, port, _ = await _start_device()
    with patch(f"{FLOW}.async_discover_devices", return_value=[]), patch(
        f"{FLOW}.async_discover_info", return_value=_dev()
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"host": "127.0.0.1", "port": port, "name": "RØDECaster Video"}
        )
    entry = result["result"]
    await hass.async_block_till_done()
    ent_reg = er.async_get(hass)
    before = {e.entity_id for e in er.async_entries_for_config_entry(ent_reg, entry.entry_id)}

    other = DeviceInfo("RCV-NEW", "NEW999", "1.5.0", 0, "127.0.0.1")
    with patch(f"{FLOW}.async_discover_devices", return_value=[other]):
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_RECONFIGURE, "entry_id": entry.entry_id},
        )
    assert result["step_id"] == "reconfigure"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"device": MANUAL}
    )
    assert result["step_id"] == "reconfigure_manual"
    with patch(f"{FLOW}.async_discover_info", return_value=other):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"host": "127.0.0.1", "port": port}
        )
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert entry.unique_id == "NEW999"
    assert entry.data["serial"] == "NEW999"
    after = {e.entity_id for e in er.async_entries_for_config_entry(ent_reg, entry.entry_id)}
    assert before == after, (before, after)

    server.close()
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_manual_cannot_connect(hass, socket_enabled):
    with patch(f"{FLOW}.async_discover_devices", return_value=[]):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": "127.0.0.1", "port": 1, "name": "x"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}
