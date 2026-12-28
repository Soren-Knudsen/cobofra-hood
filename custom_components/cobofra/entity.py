"""What the hood's entities have in common."""

from collections.abc import Awaitable
from typing import override

from homeassistant.const import CONF_ADDRESS
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.entity import Entity

from . import CobofraConfigEntry
from .const import DOMAIN
from .hood import HoodError


class CobofraEntity(Entity):
    """An entity that shows a part of the hood's state."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_should_poll = False

    def __init__(self, entry: CobofraConfigEntry, kind: str) -> None:
        """Tie the entity to the hood's device."""
        address = entry.data[CONF_ADDRESS]
        self.hood = entry.runtime_data
        self._attr_unique_id = f"{address}_{kind}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, address)},
            connections={(CONNECTION_BLUETOOTH, address)},
            manufacturer="Cobofra",
            name=entry.title,
        )

    @property
    @override
    def available(self) -> bool:
        """Only show a state that comes from a live connection."""
        return self.hood.connected

    @override
    async def async_added_to_hass(self) -> None:
        """Follow the hood."""
        self.async_on_remove(self.hood.add_listener(self.async_write_ha_state))

    async def _run(self, command: Awaitable[None]) -> None:
        try:
            await command
        except HoodError as error:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="command_failed",
                translation_placeholders={"error": str(error)},
            ) from error
