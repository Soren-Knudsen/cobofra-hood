import pytest

from custom_components.cobofra import protocol
from custom_components.cobofra.protocol import HoodState

PIN = bytes.fromhex("152b")


@pytest.mark.parametrize(
    ("message", "recorded"),
    [
        (protocol.read_status(PIN), "00 15 2b 01 01 00 00"),
        (protocol.set_light(PIN, True), "00 15 2b 02 09 64 00 00"),
        (protocol.set_light(PIN, False), "00 15 2b 02 09 00 00 00"),
        (protocol.set_speed(PIN, 0), "00 15 2b 03 07 00 00 00"),
        (protocol.set_speed(PIN, 1), "00 15 2b 02 07 01 00 00"),
        (protocol.set_speed(PIN, 2), "00 15 2b 02 07 02 00 00"),
        (protocol.set_speed(PIN, 3), "00 15 2b 03 07 03 00 00"),
        (protocol.set_speed(PIN, 4), "00 15 2b 03 07 04 00 00"),
        (protocol.set_pin(PIN), "00 00 00 03 05 15 2b 00 00"),
    ],
)
def test_commands_match_the_recording(message, recorded):
    assert message.hex(" ") == recorded


@pytest.mark.parametrize(
    ("recorded", "state"),
    [
        ("00 15 2b 06 01 00 00 00 01 00", HoodState(0, False)),
        ("00 15 2b 06 01 04 64 00 01 00", HoodState(4, True)),
        ("00 15 2b 02 07 00", None),
        ("00 15 2b 05 0f 67 02 00 00", None),
    ],
)
def test_messages_from_the_recording(recorded, state):
    message = protocol.parse(bytes.fromhex(recorded))
    assert (message.pin, message.state) == (PIN, state)


@pytest.mark.parametrize("junk", ["", "df", "00 15 2b 06", "00 15 2b 06 01", "00 15 2b 06 01 09 00", "01 15 2b 06 01 00 00"])
def test_junk_is_ignored(junk):
    assert protocol.parse(bytes.fromhex(junk)) is None


@pytest.mark.parametrize("pin", ["", "123", "12345", "12a4", "١٢٣٤", " 123"])
def test_bad_pins_are_refused(pin):
    with pytest.raises(ValueError):
        protocol.encode_pin(pin)
