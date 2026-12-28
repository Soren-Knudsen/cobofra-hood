"""Control a Cobofra cooker hood over Bluetooth."""

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, CONF_PIN, EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import Event, HomeAssistant
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady

from .const import DOMAIN
from .hood import Hood, HoodError, WrongPin
from .protocol import encode_pin

PLATFORMS = [Platform.FAN, Platform.LIGHT]

type CobofraConfigEntry = ConfigEntry[Hood]


async def async_setup_entry(hass: HomeAssistant, entry: CobofraConfigEntry) -> bool:
    """Connect to the hood and add its entities."""
    address: str = entry.data[CONF_ADDRESS]
    hood = Hood(
        entry.title,
        encode_pin(entry.data[CONF_PIN]),
        lambda: bluetooth.async_ble_device_from_address(hass, address, connectable=True),
    )
    try:
        await hood.connect()
    except WrongPin as error:
        raise ConfigEntryError(translation_domain=DOMAIN, translation_key="wrong_pin") from error
    except HoodError as error:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="not_reachable",
            translation_placeholders={
                "error": str(error),
                "reason": bluetooth.async_address_reachability_diagnostics(
                    hass, address, bluetooth.BluetoothReachabilityIntent.CONNECTION
                ),
            },
        ) from error

    entry.runtime_data = hood

    async def stop(_: Event) -> None:
        await hood.disconnect()

    entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, stop))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_create_background_task(hass, hood.run(), f"cobofra {address}")
    return True


async def async_unload_entry(hass: HomeAssistant, entry: CobofraConfigEntry) -> bool:
    """Remove the entities and let go of the hood."""
    if unloaded := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        await entry.runtime_data.disconnect()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: CobofraConfigEntry) -> None:
    """Let Home Assistant find the hood again after it was removed."""
    bluetooth.async_rediscover_address(hass, entry.data[CONF_ADDRESS])
