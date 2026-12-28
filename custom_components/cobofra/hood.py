"""Keeps one connection to the hood open and its state up to date."""

import asyncio
from collections.abc import Callable
import contextlib
import logging

from bleak.backends.device import BLEDevice
from bleak.exc import BleakError
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection

from . import protocol
from .const import COMMAND_UUID, RESPONSE_UUID
from .protocol import HoodState

_LOGGER = logging.getLogger(__name__)

REPLY_TIMEOUT = 5
CHECK_INTERVAL = 30
RECONNECT_DELAYS = (2, 5, 15, 30, 60)


class HoodError(Exception):
    """The hood could not be reached or did not confirm a command."""


class WrongPin(HoodError):
    """The hood answers with a different PIN than the configured one."""


class Hood:
    """The connection to one hood."""

    def __init__(self, name: str, pin: bytes, find_device: Callable[[], BLEDevice | None]) -> None:
        """`find_device` returns the best current route to the hood, or None."""
        self.name = name
        self.state: HoodState | None = None
        self._pin = pin
        self._find_device = find_device
        self._client: BleakClientWithServiceCache | None = None
        self._command_lock = asyncio.Lock()
        self._news = asyncio.Condition()
        self._messages = 0
        self._wrong_pin = False
        self._disconnected = asyncio.Event()
        self._listeners: set[Callable[[], None]] = set()
        self._pending: set[asyncio.Task[None]] = set()

    @property
    def connected(self) -> bool:
        """Whether the state is live."""
        return self._client is not None and self._client.is_connected and self.state is not None

    def add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Call `listener` on every change. Returns a function that stops it."""
        self._listeners.add(listener)
        return lambda: self._listeners.discard(listener)

    async def connect(self) -> None:
        """Connect and read the state."""
        device = self._find_device()
        if device is None:
            raise HoodError("The hood is not in range of any Bluetooth adapter")
        self._disconnected.clear()
        self._wrong_pin = False
        try:
            self._client = await establish_connection(
                BleakClientWithServiceCache,
                device,
                self.name,
                disconnected_callback=self._on_disconnect,
                ble_device_callback=lambda: self._find_device() or device,
            )
            await self._client.start_notify(RESPONSE_UUID, self._on_message)
            await self.refresh()
        except (BleakError, TimeoutError) as error:
            await self.disconnect()
            raise HoodError(f"Could not connect to the hood: {error}") from error
        except BaseException:
            await self.disconnect()
            raise

    async def disconnect(self) -> None:
        """Close the connection, so that the app can use the hood."""
        client, self._client = self._client, None
        self.state = None
        if client is not None:
            with contextlib.suppress(BleakError, TimeoutError):
                await client.disconnect()
        self._notify()

    async def run(self) -> None:
        """Check the connection now and then, and restore it when it is lost."""
        failures = 0
        while True:
            if self.connected:
                failures = 0
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(CHECK_INTERVAL):
                        await self._disconnected.wait()
                if self.connected:
                    try:
                        await self.refresh()
                    except HoodError as error:
                        _LOGGER.debug("%s stopped answering: %s", self.name, error)
                        await self.disconnect()
                continue
            await asyncio.sleep(RECONNECT_DELAYS[min(failures, len(RECONNECT_DELAYS) - 1)])
            failures += 1
            try:
                await self.connect()
            except HoodError as error:
                _LOGGER.debug("Could not reconnect to %s: %s", self.name, error)

    async def refresh(self) -> None:
        """Read the state from the hood."""
        async with self._command_lock:
            await self._send(protocol.read_status(self._pin), lambda state: True)

    async def set_light(self, on: bool) -> None:
        """Turn the light on or off and wait for the hood to confirm it."""
        async with self._command_lock:
            await self._send(protocol.set_light(self._pin, on), lambda state: state.light is on)

    async def set_speed(self, speed: int) -> None:
        """Set the fan speed and wait for the hood to confirm it."""
        async with self._command_lock:
            await self._send(protocol.set_speed(self._pin, speed), lambda state: state.speed == speed)

    async def _send(self, command: bytes, done: Callable[[HoodState], bool]) -> None:
        client = self._client
        if client is None or not client.is_connected:
            raise HoodError("The hood is not connected")
        seen = self._messages

        def answered() -> bool:
            return self._wrong_pin or (
                self._messages > seen and self.state is not None and done(self.state)
            )

        try:
            async with asyncio.timeout(REPLY_TIMEOUT):
                await client.write_gatt_char(COMMAND_UUID, command, response=False)
                async with self._news:
                    await self._news.wait_for(answered)
        except TimeoutError as error:
            raise HoodError("The hood did not confirm the command") from error
        except BleakError as error:
            raise HoodError(f"Could not send the command: {error}") from error
        if self._wrong_pin:
            raise WrongPin("The hood uses a different PIN")

    def _on_message(self, _: object, data: bytearray) -> None:
        message = protocol.parse(bytes(data))
        if message is None:
            _LOGGER.debug("Unknown message from %s: %s", self.name, data.hex(" "))
            return
        self._wrong_pin = message.pin != self._pin
        if message.state is None and not self._wrong_pin:
            return
        if not self._wrong_pin:
            changed = message.state != self.state
            self.state = message.state
            self._messages += 1
            if changed:
                self._notify()
        task = asyncio.get_running_loop().create_task(self._wake())
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)

    async def _wake(self) -> None:
        async with self._news:
            self._news.notify_all()

    def _on_disconnect(self, client: BleakClientWithServiceCache) -> None:
        if client is self._client or self._client is None:
            self.state = None
            self._disconnected.set()
            self._notify()

    def _notify(self) -> None:
        for listener in list(self._listeners):
            listener()
