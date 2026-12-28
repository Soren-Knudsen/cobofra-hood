"""The hood's messages, as recorded from the MY HOOD app.

Only messages seen in a recording are built here. See docs/development.md for the
protocol and for what is still unknown.
"""

from dataclasses import dataclass

SPEEDS = 4

_READ_STATUS = bytes.fromhex("01010000")
_LIGHT = {True: bytes.fromhex("0209640000"), False: bytes.fromhex("0209000000")}
# The app uses 02 for speeds 1 and 2, and 03 for the rest. The reason is unknown.
_SPEED = {
    0: bytes.fromhex("0307000000"),
    1: bytes.fromhex("0207010000"),
    2: bytes.fromhex("0207020000"),
    3: bytes.fromhex("0307030000"),
    4: bytes.fromhex("0307040000"),
}
_STATUS = bytes.fromhex("0601")


@dataclass(frozen=True)
class HoodState:
    """What the hood reports about itself."""

    speed: int
    light: bool


@dataclass(frozen=True)
class Message:
    """A message from the hood. `state` is set only for status messages."""

    pin: bytes
    state: HoodState | None


def encode_pin(pin: str) -> bytes:
    """Turn a four-digit PIN into the two bytes used in every message."""
    if len(pin) != 4 or not (pin.isascii() and pin.isdigit()):
        raise ValueError("The PIN must be four digits")
    return bytes((int(pin[2:]), int(pin[:2])))


def read_status(pin: bytes) -> bytes:
    """Ask for the current state."""
    return b"\x00" + pin + _READ_STATUS


def set_light(pin: bytes, on: bool) -> bytes:
    """Turn the light on or off."""
    return b"\x00" + pin + _LIGHT[on]


def set_speed(pin: bytes, speed: int) -> bytes:
    """Set the fan speed; 0 is off."""
    return b"\x00" + pin + _SPEED[speed]


def set_pin(new: bytes) -> bytes:
    """Give the hood a new PIN. The app sent this without the old one."""
    return b"\x00\x00\x00\x03\x05" + new + b"\x00\x00"


def parse(data: bytes) -> Message | None:
    """Read a message from the hood, or return None if it is not one."""
    if len(data) < 5 or data[0] != 0:
        return None
    state = None
    if data[3:5] == _STATUS:
        if len(data) < 7 or data[5] > SPEEDS:
            return None
        state = HoodState(speed=data[5], light=data[6] > 0)
    return Message(pin=bytes(data[1:3]), state=state)
