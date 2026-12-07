"""Config flow for the RØDECaster Video integration.

Setup and "Neu konfigurieren" both search the network for RØDECaster Video
devices and offer them in a dropdown; the IP can still be typed manually.
"""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .client import (
    CannotConnect,
    DeviceInfo,
    async_discover_devices,
    async_discover_info,
    async_test_connection,
)
from .const import CONF_SERIAL, DEFAULT_PORT, DOMAIN

_LOGGER = logging.getLogger(__name__)

CONF_DEVICE = "device"
MANUAL = "__manual__"
DEFAULT_NAME = "RØDECaster Video"


def _port_validator():
    return vol.All(vol.Coerce(int), vol.Range(min=1, max=65535))


def _device_label(device: DeviceInfo, current_host: str | None = None) -> str:
    label = f"{device.name or DEFAULT_NAME} – {device.host}"
    if device.serial:
        label += f" (SN {device.serial})"
    if current_host and device.host == current_host:
        label += " ✓ aktuell"
    return label


class RodecasterVideoConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for the RØDECaster Video."""

    VERSION = 1

    def __init__(self) -> None:
        self._devices: dict[str, DeviceInfo] = {}

    # ----------------------------------------------------------------- helpers

    async def _scan(self) -> None:
        self._devices = {d.host: d for d in await async_discover_devices() if d.host}

    def _device_schema(self, current_host: str | None = None) -> vol.Schema:
        options = [
            SelectOptionDict(value=host, label=_device_label(dev, current_host))
            for host, dev in self._devices.items()
        ]
        options.append(SelectOptionDict(value=MANUAL, label="IP-Adresse manuell eingeben …"))
        default = current_host if current_host in self._devices else options[0]["value"]
        return vol.Schema(
            {
                vol.Required(CONF_DEVICE, default=default): SelectSelector(
                    SelectSelectorConfig(options=options, mode=SelectSelectorMode.LIST)
                )
            }
        )

    async def _validate(
        self, host: str, port: int, known: DeviceInfo | None = None
    ) -> tuple[dict[str, Any] | None, dict[str, str]]:
        host = host.strip()
        try:
            await async_test_connection(host, port)
        except CannotConnect:
            return None, {"base": "cannot_connect"}
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Unexpected error while connecting")
            return None, {"base": "unknown"}

        info = known or await async_discover_info(host)
        data: dict[str, Any] = {CONF_HOST: host, CONF_PORT: port}
        if info is not None:
            data[CONF_SERIAL] = info.serial
            data["model"] = info.model
            data["sw_version"] = info.sw_version
            data["device_name"] = info.name
        return data, {}

    async def _create(self, data: dict[str, Any], name: str | None = None) -> ConfigFlowResult:
        await self.async_set_unique_id(data.get(CONF_SERIAL) or data[CONF_HOST])
        self._abort_if_unique_id_configured(updates={CONF_HOST: data[CONF_HOST]})
        return self.async_create_entry(title=name or DEFAULT_NAME, data=data)

    def _configured_serials(self) -> set[str]:
        return {e.unique_id for e in self._async_current_entries() if e.unique_id}

    # -------------------------------------------------------------- user setup

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Search the network and let the user pick a device."""
        errors: dict[str, str] = {}
        if user_input is None:
            await self._scan()
            configured = self._configured_serials()
            self._devices = {
                h: d for h, d in self._devices.items() if d.serial not in configured
            }
            if not self._devices:
                return await self.async_step_manual()
        else:
            choice = user_input[CONF_DEVICE]
            if choice == MANUAL:
                return await self.async_step_manual()
            data, errors = await self._validate(choice, DEFAULT_PORT, self._devices.get(choice))
            if data is not None:
                return await self._create(data)

        return self.async_show_form(
            step_id="user",
            data_schema=self._device_schema(),
            errors=errors,
            description_placeholders={"count": str(len(self._devices))},
        )

    async def async_step_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Enter IP address and port by hand."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data, errors = await self._validate(user_input[CONF_HOST], user_input[CONF_PORT])
            if data is not None:
                return await self._create(data, user_input.get(CONF_NAME))

        defaults = user_input or {}
        schema = vol.Schema(
            {
                vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, "")): str,
                vol.Required(CONF_PORT, default=defaults.get(CONF_PORT, DEFAULT_PORT)): _port_validator(),
                vol.Optional(CONF_NAME, default=defaults.get(CONF_NAME, DEFAULT_NAME)): str,
            }
        )
        return self.async_show_form(step_id="manual", data_schema=schema, errors=errors)

    # ------------------------------------------------------------- reconfigure

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick another device / new IP for an existing entry."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is None:
            await self._scan()
        else:
            choice = user_input[CONF_DEVICE]
            if choice == MANUAL:
                return await self.async_step_reconfigure_manual()
            data, errors = await self._validate(
                choice, entry.data.get(CONF_PORT, DEFAULT_PORT), self._devices.get(choice)
            )
            if data is not None:
                return self._finish_reconfigure(entry, data)

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self._device_schema(entry.data[CONF_HOST]),
            errors=errors,
            description_placeholders={
                "count": str(len(self._devices)),
                "current": entry.data[CONF_HOST],
            },
        )

    async def async_step_reconfigure_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Enter a new IP address / port by hand."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data, errors = await self._validate(user_input[CONF_HOST], user_input[CONF_PORT])
            if data is not None:
                return self._finish_reconfigure(entry, data)

        schema = vol.Schema(
            {
                vol.Required(CONF_HOST, default=entry.data[CONF_HOST]): str,
                vol.Required(
                    CONF_PORT, default=entry.data.get(CONF_PORT, DEFAULT_PORT)
                ): _port_validator(),
            }
        )
        return self.async_show_form(
            step_id="reconfigure_manual", data_schema=schema, errors=errors
        )

    def _finish_reconfigure(self, entry: ConfigEntry, data: dict[str, Any]) -> ConfigFlowResult:
        new_unique_id = data.get(CONF_SERIAL) or entry.unique_id
        if new_unique_id != entry.unique_id and any(
            e.unique_id == new_unique_id
            for e in self._async_current_entries()
            if e.entry_id != entry.entry_id
        ):
            return self.async_abort(reason="already_configured")
        return self.async_update_reload_and_abort(
            entry, unique_id=new_unique_id, data_updates=data
        )
