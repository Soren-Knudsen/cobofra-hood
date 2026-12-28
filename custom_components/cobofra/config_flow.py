"""Setup of the hood in the Home Assistant interface."""

from typing import Any, override

import probatio

from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_ble_device_from_address,
    async_discovered_service_info,
)
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_ADDRESS, CONF_PIN

from .const import DOMAIN, SERVICE_UUID
from .hood import Hood, HoodError, WrongPin
from .protocol import encode_pin

DEFAULT_NAME = "Cobofra"


class CobofraConfigFlow(ConfigFlow, domain=DOMAIN):
    """Pick the hood, enter its PIN and try to connect."""

    VERSION = 1

    def __init__(self) -> None:
        """Start without a hood."""
        self._hoods: dict[str, str] = {}

    @override
    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle a hood that Home Assistant found by itself."""
        await self.async_set_unique_id(discovery_info.address)
        self._abort_if_unique_id_configured()
        self._add(discovery_info)
        self.context["title_placeholders"] = {"name": self._hoods[discovery_info.address]}
        return await self.async_step_user()

    @override
    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the hood and its PIN."""
        errors: dict[str, str] = {}
        if user_input is not None:
            address = user_input[CONF_ADDRESS]
            await self.async_set_unique_id(address, raise_on_progress=False)
            self._abort_if_unique_id_configured()
            if not (errors := await self._try(address, user_input[CONF_PIN])):
                return self.async_create_entry(title=DEFAULT_NAME, data=user_input)
        elif not self._hoods:
            configured = self._async_current_ids(include_ignore=False)
            for info in async_discovered_service_info(self.hass, connectable=True):
                if SERVICE_UUID in info.service_uuids and info.address not in configured:
                    self._add(info)
        if not self._hoods:
            return self.async_abort(reason="no_devices_found")
        schema = probatio.Schema(
            {
                probatio.Required(CONF_ADDRESS, default=next(iter(self._hoods))): probatio.In(
                    self._hoods
                ),
                probatio.Required(CONF_PIN): str,
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the PIN."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                encode_pin(user_input[CONF_PIN])
            except ValueError:
                errors = {CONF_PIN: "invalid_pin"}
            else:
                # The hood takes one connection at a time, so the entry lets go during the check.
                await self.hass.config_entries.async_unload(entry.entry_id)
                try:
                    errors = await self._try(entry.data[CONF_ADDRESS], user_input[CONF_PIN])
                    if not errors:
                        return self.async_update_and_abort(entry, data_updates=user_input)
                finally:
                    self.hass.config_entries.async_schedule_reload(entry.entry_id)
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=probatio.Schema({probatio.Required(CONF_PIN): str}),
            errors=errors,
        )

    def _add(self, info: BluetoothServiceInfoBleak) -> None:
        self._hoods[info.address] = f"{info.name or DEFAULT_NAME} ({info.address})"

    async def _try(self, address: str, pin: str) -> dict[str, str]:
        """Connect once. Returns the form errors, empty when it worked."""
        try:
            code = encode_pin(pin)
        except ValueError:
            return {CONF_PIN: "invalid_pin"}
        hood = Hood(
            DEFAULT_NAME,
            code,
            lambda: async_ble_device_from_address(self.hass, address, connectable=True),
        )
        try:
            await hood.connect()
        except WrongPin:
            return {CONF_PIN: "wrong_pin"}
        except HoodError:
            return {"base": "cannot_connect"}
        await hood.disconnect()
        return {}
