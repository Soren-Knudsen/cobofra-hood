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
        # What the command being sent waits for. The lock allows one at a time.
        self._reply: tuple[Callable[[HoodState | None], bool], asyncio.Future[None]] | None = None
        self._disconnected = asyncio.Event()
        self._listeners: set[Callable[[], None]] = set()

    @property
    def connected(self) -> bool:
        """Whether the state is live."""
        return self.state is not None

    def add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Call `listener` on every change. Returns a function that stops it."""
        self._listeners.add(listener)
        return lambda: self._listeners.discard(listener)

    async def connect(self, *, set_pin: bool = False) -> None:
        """Connect and read the state. `set_pin` first makes our PIN the hood's PIN."""
        device = self._find_device()
        if device is None:
            raise HoodError("The hood is not in range of any Bluetooth adapter")
        self._disconnected.clear()
        try:
            self._client = await establish_connection(
                BleakClientWithServiceCache,
                device,
                self.name,
                disconnected_callback=self._on_disconnect,
                ble_device_callback=lambda: self._find_device() or device,
            )
            await self._client.start_notify(RESPONSE_UUID, self._on_message)
            if set_pin:
                await self._send(protocol.set_pin(self._pin), lambda state: True)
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
        self._lost()
        if client is not None:
            with contextlib.suppress(BleakError, TimeoutError):
                await client.disconnect()

    async def run(self) -> None:
        """Hold the connection: check it, restore it, and let go of it when cancelled."""
        failures = 0
        try:
            while True:
                try:
                    if self.connected:
                        failures = 0
                        with contextlib.suppress(TimeoutError):
                            async with asyncio.timeout(CHECK_INTERVAL):
                                await self._disconnected.wait()
                        if self.connected:
                            await self.refresh()
                        continue
                    await asyncio.sleep(RECONNECT_DELAYS[min(failures, len(RECONNECT_DELAYS) - 1)])
                    failures += 1
                    await self.connect()
                except HoodError as error:
                    _LOGGER.debug("Lost %s: %s", self.name, error)
                    await self.disconnect()
        finally:
            await self.disconnect()

    async def refresh(self) -> None:
        """Read the state from the hood."""
        await self._send(protocol.read_status(self._pin), lambda state: state is not None)

    async def set_light(self, on: bool) -> None:
        """Turn the light on or off and wait for the hood to confirm it."""
        await self._send(
            protocol.set_light(self._pin, on), lambda state: state is not None and state.light is on
        )

    async def set_speed(self, speed: int) -> None:
        """Set the fan speed and wait for the hood to confirm it."""
        await self._send(
            protocol.set_speed(self._pin, speed),
            lambda state: state is not None and state.speed == speed,
        )

    async def _send(self, command: bytes, done: Callable[[HoodState | None], bool]) -> None:
        """Send a command and wait for a message that `done` accepts; it gets None without a state."""
        async with self._command_lock:
            if self._client is None or not self._client.is_connected:
                raise HoodError("The hood is not connected")
            reply = asyncio.get_running_loop().create_future()
            self._reply = (done, reply)
            try:
                async with asyncio.timeout(REPLY_TIMEOUT):
                    await self._client.write_gatt_char(COMMAND_UUID, command, response=False)
                    await reply
            except TimeoutError as error:
                raise HoodError("The hood did not confirm the command") from error
            except BleakError as error:
                raise HoodError(f"Could not send the command: {error}") from error
            finally:
                self._reply = None
                reply.cancel()  # Also keeps asyncio from logging an error nobody waited for.

    def _on_message(self, _: object, data: bytearray) -> None:
        if self._client is None:
            return  # A last message while disconnecting.
        message = protocol.parse(bytes(data))
        if message is None:
            _LOGGER.debug("Unknown message from %s: %s", self.name, data.hex(" "))
        elif message.pin != self._pin:
            self._fail(WrongPin("The hood uses a different PIN"))
        else:
            if message.state is not None and message.state != self.state:
                self.state = message.state
                self._notify()
            if self._reply and self._reply[0](message.state) and not self._reply[1].done():
                self._reply[1].set_result(None)

    def _on_disconnect(self, client: BleakClientWithServiceCache) -> None:
        # Bleak also reports attempts that failed before it handed over a connection.
        if client is self._client:
            self._disconnected.set()
            self._lost()

    def _lost(self) -> None:
        self.state = None
        self._fail(HoodError("The connection was lost"))
        self._notify()

    def _fail(self, error: HoodError) -> None:
        """End the wait for a reply, if there is one."""
        if self._reply and not self._reply[1].done():
            self._reply[1].set_exception(error)

    def _notify(self) -> None:
        for listener in list(self._listeners):
            listener()
