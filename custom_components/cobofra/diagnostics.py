"""Data for a bug report, without the PIN or address."""

from typing import Any

from homeassistant.components.bluetooth import async_last_service_info
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant

from . import CobofraConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: CobofraConfigEntry
) -> dict[str, Any]:
    """Describe the connection and the last known state."""
    hood = entry.runtime_data
    advert = async_last_service_info(hass, entry.data[CONF_ADDRESS], connectable=True)
    return {
        "connected": hood.connected,
        "state": {"speed": hood.state.speed, "light": hood.state.light} if hood.state else None,
        "signal": advert.rssi if advert else None,
    }
