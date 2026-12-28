import asyncio
from datetime import timedelta
import gc
from unittest.mock import patch

from bleak.exc import BleakError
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


async def test_a_lost_connection_fails_the_command_at_once(hass, hood, running):
    hood.silent = True
    asyncio.get_running_loop().call_later(0.01, hood.drop)
    with pytest.raises(HoodError, match="connection was lost"):
        await running.runtime_data.set_light(True)


async def test_unloading_fails_a_waiting_command_at_once(hass, hood, running):
    hood.silent = True
    command = asyncio.create_task(running.runtime_data.set_light(True))
    await asyncio.sleep(0)
    await hass.config_entries.async_unload(running.entry_id)
    with pytest.raises(HoodError, match="connection was lost"):
        await command


async def test_a_drop_during_the_write_is_reported_once(hass, hood, running):
    async def drop(*_, **__):
        hood.drop()
        raise BleakError("gone")

    hood.write_gatt_char = drop
    problems = []
    hass.loop.set_exception_handler(lambda _, context: problems.append(context["message"]))
    with pytest.raises(HoodError, match="gone"):
        await running.runtime_data.set_light(True)
    gc.collect()
    assert problems == []


async def test_a_message_while_disconnecting_does_not_revive_the_connection(hass, hood, running):
    hood.disconnect_delay = 0.02
    asyncio.get_running_loop().call_later(0.01, hood.push)
    await running.runtime_data.disconnect()
    assert not running.runtime_data.connected


async def test_another_pin_while_idle_does_not_spoil_the_next_command(hass, hood, running):
    hood.notify(None, bytearray.fromhex("00 ff ff 02 07 00"))
    hood.answer_delay = 0.01
    await call(hass, "light", "turn_on")
    assert hass.states.get(LIGHT).state == "on"


async def test_a_connection_that_needed_a_second_attempt_is_not_polled(hass, hood, entry):
    hood.failed_attempts = 1
    hood.answer_delay = 0.001
    assert await hass.config_entries.async_setup(entry.entry_id)
    await asyncio.sleep(0.1)
    assert len(hood.received) == 1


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


async def test_a_slow_unload_does_not_reconnect(hass, hood, running):
    hood.disconnect_delay = 0.1
    with patch("custom_components.cobofra.hood.RECONNECT_DELAYS", (0,)):
        assert await hass.config_entries.async_unload(running.entry_id)
    assert (hood.connections, hood.is_connected) == (1, False)


async def test_a_failed_setup_lets_go_of_the_hood(hass, hood, entry):
    with patch.object(hass.config_entries, "async_forward_entry_setups", side_effect=RuntimeError):
        assert not await hass.config_entries.async_setup(entry.entry_id)
    assert not hood.is_connected


async def test_stopping_home_assistant_lets_go_of_the_hood(hass, hood, running):
    await hass.async_stop(force=True)
    assert not hood.is_connected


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
