from unittest.mock import patch

from conftest import ADDRESS, PIN
from home_assistant_bluetooth import BluetoothServiceInfoBleak
import pytest

from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData
from custom_components.cobofra.const import CONF_SET_PIN, DOMAIN, SERVICE_UUID
from homeassistant.config_entries import SOURCE_BLUETOOTH, SOURCE_USER, ConfigEntryState
from homeassistant.const import CONF_ADDRESS, CONF_PIN
from homeassistant.data_entry_flow import FlowResultType


def advert(uuids=(SERVICE_UUID,)):
    return BluetoothServiceInfoBleak(
        name="Cobofra", address=ADDRESS, rssi=-60, manufacturer_data={}, service_data={},
        service_uuids=list(uuids), source="local", device=BLEDevice(ADDRESS, "Cobofra", {}),
        advertisement=AdvertisementData(None, {}, {}, list(uuids), None, -60, ()),
        connectable=True, time=0, tx_power=None,
    )


async def start(hass, source, data=None, found=()):
    with patch("custom_components.cobofra.config_flow.async_discovered_service_info", return_value=list(found)):
        return await hass.config_entries.flow.async_init(DOMAIN, context={"source": source}, data=data)


async def finish(hass, result, pin=PIN, **more):
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ADDRESS: ADDRESS, CONF_PIN: pin, **more}
    )


@pytest.mark.parametrize("source", [SOURCE_BLUETOOTH, SOURCE_USER])
async def test_setup(hass, hood, source):
    if source == SOURCE_BLUETOOTH:
        result = await start(hass, source, advert())
    else:
        result = await start(hass, source, found=[advert()])
    assert (result["type"], result["errors"]) == (FlowResultType.FORM, {})
    result = await finish(hass, result)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_ADDRESS: ADDRESS, CONF_PIN: PIN}
    await hass.async_block_till_done()
    assert result["result"].state is ConfigEntryState.LOADED


async def test_wrong_pin_can_be_corrected(hass, hood):
    result = await start(hass, SOURCE_BLUETOOTH, advert())
    result = await finish(hass, result, "1111")
    assert result["errors"] == {CONF_PIN: "wrong_pin"}
    assert not hood.is_connected
    result = await finish(hass, result, "12")
    assert result["errors"] == {CONF_PIN: "invalid_pin"}
    assert (await finish(hass, result))["type"] is FlowResultType.CREATE_ENTRY


async def test_unreachable_hood(hass, hood):
    hood.unreachable = True
    result = await finish(hass, await start(hass, SOURCE_BLUETOOTH, advert()))
    assert result["errors"] == {"base": "cannot_connect"}


async def test_nothing_or_something_else_found(hass, hood):
    assert (await start(hass, SOURCE_USER))["reason"] == "no_devices_found"
    assert (await start(hass, SOURCE_USER, found=[advert(())]))["reason"] == "no_devices_found"


async def test_known_hood_is_not_added_twice(hass, hood, entry):
    result = await start(hass, SOURCE_BLUETOOTH, advert())
    assert result["reason"] == "already_configured"


async def test_change_the_pin(hass, hood, running):
    result = await running.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_PIN: "x"})
    assert result["errors"] == {CONF_PIN: "invalid_pin"}
    hood.pin = bytes((22, 11))
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_PIN: "1122"})
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert running.data[CONF_PIN] == "1122" and running.state is ConfigEntryState.LOADED


@pytest.mark.parametrize(
    ("unreachable", "errors"), [(False, {CONF_PIN: "wrong_pin"}), (True, {"base": "cannot_connect"})]
)
async def test_a_new_pin_that_does_not_work_is_not_saved(hass, hood, running, unreachable, errors):
    result = await running.start_reconfigure_flow(hass)
    hood.unreachable = unreachable
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_PIN: "9999"})
    assert (result["type"], result["errors"]) == (FlowResultType.FORM, errors)
    assert running.data[CONF_PIN] == PIN


async def test_the_old_pin_keeps_working_after_a_wrong_new_one(hass, hood, running):
    result = await running.start_reconfigure_flow(hass)
    await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_PIN: "9999"})
    await hass.async_block_till_done()
    assert running.state is ConfigEntryState.LOADED and hood.is_connected


async def test_a_malformed_new_pin_does_not_interrupt_the_hood(hass, hood, running):
    result = await running.start_reconfigure_flow(hass)
    await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_PIN: "x"})
    await hass.async_block_till_done()
    assert hood.is_connected and hood.connections == 1


SET_PIN_1122 = "00 00 00 03 05 16 0b 00 00"


async def test_setup_with_a_new_pin(hass, hood):
    result = await finish(hass, await start(hass, SOURCE_BLUETOOTH, advert()), "1122", set_pin=True)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_ADDRESS: ADDRESS, CONF_PIN: "1122"}
    await hass.async_block_till_done()
    assert result["result"].state is ConfigEntryState.LOADED
    assert hood.received.count(SET_PIN_1122) == 1 and hood.pin == bytes((22, 11))


async def test_the_pin_is_only_set_when_asked(hass, hood):
    result = await finish(hass, await start(hass, SOURCE_BLUETOOTH, advert()), "1122")
    assert result["errors"] == {CONF_PIN: "wrong_pin"}
    await finish(hass, result, "12", set_pin=True)
    await finish(hass, result)
    await hass.async_block_till_done()
    assert not [message for message in hood.received if message.startswith("00 00 00")]


async def test_set_a_new_pin_later(hass, hood, running):
    result = await running.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PIN: "1122", CONF_SET_PIN: True}
    )
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert dict(running.data) == {CONF_ADDRESS: ADDRESS, CONF_PIN: "1122"}
    assert running.state is ConfigEntryState.LOADED
    assert hood.received.count(SET_PIN_1122) == 1


async def test_a_hood_that_keeps_its_pin(hass, hood, running):
    hood.keeps_pin = True
    result = await running.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PIN: "1122", CONF_SET_PIN: True}
    )
    assert result["errors"] == {CONF_PIN: "pin_not_set"}
    await hass.async_block_till_done()
    assert running.data[CONF_PIN] == PIN and running.state is ConfigEntryState.LOADED
