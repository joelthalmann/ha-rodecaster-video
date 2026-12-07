"""The RØDECaster Video integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .client import RodecasterVideoClient, RodecasterState
from .const import CONF_BASE_ID, CONF_SERIAL, DEFAULT_PORT, DOMAIN

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR]

type RodecasterConfigEntry = ConfigEntry[RodecasterVideoClient]


def signal_update(entry_id: str) -> str:
    """Dispatcher signal fired when the device state changes."""
    return f"{DOMAIN}_update_{entry_id}"


async def async_setup_entry(hass: HomeAssistant, entry: RodecasterConfigEntry) -> bool:
    """Set up a RØDECaster Video from a config entry."""

    # Entity/device IDs stay stable even if the entry is later pointed at
    # another device (the config entry unique_id then changes).
    if CONF_BASE_ID not in entry.data:
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_BASE_ID: entry.unique_id or entry.entry_id}
        )

    def _on_update(_state: RodecasterState) -> None:
        async_dispatcher_send(hass, signal_update(entry.entry_id))

    def _on_host_change(new_host: str) -> None:
        # The device got a new IP from DHCP: remember it.
        hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_HOST: new_host})

    client = RodecasterVideoClient(
        entry.data[CONF_HOST],
        entry.data.get(CONF_PORT, DEFAULT_PORT),
        on_update=_on_update,
        serial=entry.data.get(CONF_SERIAL),
        on_host_change=_on_host_change,
    )
    entry.runtime_data = client

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # The connection loop runs forever and reconnects on its own, so the
    # integration also loads while the device is switched off.
    client.start()
    entry.async_on_unload(client.stop)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: RodecasterConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
