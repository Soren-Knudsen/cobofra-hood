import asyncio
from datetime import timedelta
from unittest.mock import patch

from conftest import ADDRESS, PIN
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.cobofra import diagnostics
from custom_components.cobofra.hood import HoodError
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

FAN, LIGHT = "fan.cobofra", "light.cobofra"


async def call(hass, domain, service, **data):
    await hass.services.async_call(domain, service, {"entity_id": f"{domain}.cobofra", **data}, blocking=True)
    await hass.async_block_till_done()


async def test_starts_with_the_hoods_real_state(hass, hood, entry):
    hood.speed, hood.light = 3, 0x64
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(FAN).state == "on"
    assert hass.states.get(FAN).attributes["percentage"] == 75
    assert hass.states.get(LIGHT).state == "on"


async def test_light(hass, hood, running):
    await call(hass, "light", "turn_on")
    assert hood.received[-1] == "00 15 2b 02 09 64 00 00"
    assert hass.states.get(LIGHT).state == "on"
    await call(hass, "light", "turn_off")
    assert hood.received[-1] == "00 15 2b 02 09 00 00 00"
    assert hass.states.get(LIGHT).state == "off"


@pytest.mark.parametrize(("percentage", "speed"), [(1, 1), (25, 1), (26, 2), (50, 2), (75, 3), (76, 4), (100, 4), (0, 0)])
async def test_fan_speeds(hass, hood, running, percentage, speed):
    await call(hass, "fan", "set_percentage", percentage=percentage)
    assert hood.speed == speed
    assert hass.states.get(FAN).attributes["percentage"] == speed * 25


async def test_fan_turns_on_at_two_and_then_at_the_last_speed(hass, hood, running):
    await call(hass, "fan", "turn_on")
    assert hood.speed == 2
    await call(hass, "fan", "set_percentage", percentage=100)
    await call(hass, "fan", "turn_off")
    assert hood.speed == 0
    await call(hass, "fan", "turn_on")
    assert hood.speed == 4


async def test_follows_the_physical_remote(hass, hood, running):
    hood.speed, hood.light = 2, 0x64
    hood.push()
    await hass.async_block_till_done()
    assert hass.states.get(FAN).attributes["percentage"] == 50
    assert hass.states.get(LIGHT).state == "on"


async def test_an_unconfirmed_command_is_an_error_not_a_state(hass, hood, running):
    hood.silent = True
    with patch("custom_components.cobofra.hood.REPLY_TIMEOUT", 0.01), pytest.raises(HomeAssistantError):
        await call(hass, "light", "turn_on")
    assert hass.states.get(LIGHT).state == "off"


async def test_lost_connection_shows_as_unavailable_and_comes_back(hass, hood, running):
    hood.light = 0x64
    hood.drop()
    await hass.async_block_till_done()
    assert hass.states.get(LIGHT).state == "unavailable"
    assert hass.states.get(FAN).state == "unavailable"
    with pytest.raises(HoodError):
        await running.runtime_data.set_light(True)
    with patch("custom_components.cobofra.hood.RECONNECT_DELAYS", (0,)):
        await wait_for(hass, lambda: hass.states.get(LIGHT).state == "on")
    assert hood.connections == 2


async def wait_for(hass, condition, seconds=5):
    async with asyncio.timeout(seconds):
        while not condition():
            await asyncio.sleep(0.01)
            await hass.async_block_till_done()


async def test_out_of_range_retries_later(hass, hood, entry):
    hood.unreachable = True
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    hood.unreachable = False
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=5))
    await wait_for(hass, lambda: entry.state is ConfigEntryState.LOADED)


async def test_wrong_pin_stops_setup_and_lets_go_of_the_hood(hass, hood, entry):
    hood.pin = b"\x01\x02"
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert not hood.is_connected


async def test_unload_lets_go_of_the_hood(hass, hood, running):
    assert await hass.config_entries.async_unload(running.entry_id)
    assert not hood.is_connected
    assert hass.states.get(FAN).state == "unavailable"


async def test_only_known_commands_are_ever_sent(hass, hood, running):
    for percentage in range(0, 101, 5):
        await call(hass, "fan", "set_percentage", percentage=percentage)
    await call(hass, "light", "toggle")
    assert {m[9:] for m in hood.received} <= {
        "01 01 00 00", "02 09 64 00 00", "02 09 00 00 00", "03 07 00 00 00",
        "02 07 01 00 00", "02 07 02 00 00", "03 07 03 00 00", "03 07 04 00 00",
    }


async def test_diagnostics_hold_no_pin_or_address(hass, hood, running):
    data = await diagnostics.async_get_config_entry_diagnostics(hass, running)
    assert data["connected"] and data["state"] == {"speed": 0, "light": False}
    assert PIN not in str(data) and ADDRESS not in str(data)
