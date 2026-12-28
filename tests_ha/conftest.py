"""A simulated hood that answers the way the real one did on 2026-12-28."""

import asyncio
from unittest.mock import patch

from bleak.exc import BleakError
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.cobofra.const import COMMAND_UUID, DOMAIN, RESPONSE_UUID
from homeassistant.const import CONF_ADDRESS, CONF_PIN

ADDRESS = "C0:00:00:00:00:01"
PIN = "4321"  # Made up. In messages: 15 2b.


class FakeHood:
    def __init__(self):
        self.pin = bytes.fromhex("152b")
        self.speed = self.light = 0
        self.received: list[str] = []
        self.silent = self.unreachable = self.keeps_pin = False
        self.is_connected = False
        self.connections = 0
        self.failed_attempts = 0
        self.answer_delay = self.disconnect_delay = 0
        self.notify = self.on_disconnect = None

    async def establish(self, client_class, device, name, disconnected_callback=None, **kwargs):
        if self.unreachable:
            raise BleakError("out of range")
        if self.is_connected:
            raise BleakError("already connected to something else")
        for _ in range(self.failed_attempts):
            disconnected_callback(object())  # The link came up and dropped, and Bleak tried again.
        self.is_connected = True
        self.connections += 1
        self.on_disconnect = disconnected_callback
        return self

    async def start_notify(self, uuid, callback):
        assert uuid == RESPONSE_UUID
        self.notify = callback

    async def disconnect(self):
        self.drop()
        await asyncio.sleep(self.disconnect_delay)

    def drop(self):
        if self.is_connected:
            self.is_connected = False
            self.on_disconnect(self)

    async def write_gatt_char(self, uuid, data, response):
        assert (uuid, response) == (COMMAND_UUID, False)
        self.received.append(data.hex(" "))
        if self.silent:
            return
        body = data[3:]
        if body[:2] == b"\x03\x05":  # A new PIN. The hood confirms it, but sends no status.
            if not self.keeps_pin:
                self.pin = bytes(body[2:4])
            self.answer(b"\x02\x05\x00")
            return
        if body[1] == 0x07:
            self.speed = body[2]
        elif body[1] == 0x09:
            self.light = body[2]
        if body[0] != 0x01:
            self.answer(bytes([0x02, body[1], 0x00]))
        self.push()

    def push(self):
        self.answer(bytes([0x06, 0x01, self.speed, self.light, 0x00, 0x01, 0x00]))

    def answer(self, body):
        message = bytearray(b"\x00" + self.pin + body)
        if self.answer_delay:
            asyncio.get_running_loop().call_later(self.answer_delay, self.notify, None, message)
        else:
            self.notify(None, message)


@pytest.fixture(autouse=True)
def _auto(enable_custom_integrations, enable_bluetooth):
    """Load custom integrations, and use a Bluetooth stack without hardware."""


@pytest.fixture
def hood():
    fake = FakeHood()
    with (
        patch("custom_components.cobofra.hood.establish_connection", fake.establish),
        patch("custom_components.cobofra.bluetooth.async_ble_device_from_address", return_value=object()),
        patch("custom_components.cobofra.config_flow.async_ble_device_from_address", return_value=object()),
    ):
        yield fake


@pytest.fixture
def entry(hass):
    entry = MockConfigEntry(
        domain=DOMAIN, title="Cobofra", unique_id=ADDRESS, data={CONF_ADDRESS: ADDRESS, CONF_PIN: PIN}
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
async def running(hass, hood, entry):
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry
