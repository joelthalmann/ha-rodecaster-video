"""Binary sensors for the RØDECaster Video."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import CONF_HOST, EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import RodecasterConfigEntry, signal_update
from .client import RodecasterState
from .const import CONF_BASE_ID, CONF_SERIAL, DOMAIN, MANUFACTURER, MODEL_NAMES


@dataclass(frozen=True, kw_only=True)
class RodecasterBinarySensorDescription(BinarySensorEntityDescription):
    """Describes a RØDECaster Video binary sensor."""

    value_fn: Callable[[RodecasterState], bool]


SENSORS: tuple[RodecasterBinarySensorDescription, ...] = (
    RodecasterBinarySensorDescription(
        key="online",
        translation_key="online",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: s.connected,
    ),
    RodecasterBinarySensorDescription(
        key="recording",
        translation_key="recording",
        device_class=BinarySensorDeviceClass.RUNNING,
        value_fn=lambda s: s.recording,
    ),
    RodecasterBinarySensorDescription(
        key="streaming",
        translation_key="streaming",
        device_class=BinarySensorDeviceClass.RUNNING,
        value_fn=lambda s: s.streaming,
    ),
    RodecasterBinarySensorDescription(
        key="on_air",
        translation_key="on_air",
        value_fn=lambda s: s.on_air,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RodecasterConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the binary sensors."""
    async_add_entities(RodecasterBinarySensor(entry, desc) for desc in SENSORS)


class RodecasterBinarySensor(BinarySensorEntity):
    """A RØDECaster Video binary sensor (push updated)."""

    entity_description: RodecasterBinarySensorDescription
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self, entry: RodecasterConfigEntry, description: RodecasterBinarySensorDescription
    ) -> None:
        self.entity_description = description
        self._entry = entry
        self._client = entry.runtime_data
        base_id = entry.data.get(CONF_BASE_ID) or entry.unique_id or entry.entry_id
        self._attr_unique_id = f"{base_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, base_id)},
            manufacturer=MANUFACTURER,
            model=MODEL_NAMES.get(entry.data.get("model"), "RØDECaster Video"),
            name=entry.title,
            serial_number=entry.data.get(CONF_SERIAL),
            sw_version=entry.data.get("sw_version"),
        )

    @property
    def is_on(self) -> bool:
        """Return the sensor state."""
        return self.entity_description.value_fn(self._client.state)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Extra attributes for the recording/streaming sensors."""
        state = self._client.state
        key = self.entity_description.key
        if key == "recording":
            return {"record_enabled": state.record_enabled}
        if key == "streaming":
            return {"stream_enabled": state.stream_enabled}
        if key == "online":
            return {CONF_HOST: self._client.host, "port": self._client.port}
        return None

    async def async_added_to_hass(self) -> None:
        """Subscribe to state updates."""
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, signal_update(self._entry.entry_id), self._handle_update
            )
        )

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()
