"""Synthetic traces only: the payload bytes here are made up, not hood commands."""

import asyncio
import json
import struct
import uuid
from contextlib import asynccontextmanager
from dataclasses import asdict, replace

import pytest

from cobofra_tool import att, cli, live, timeline, trace
from cobofra_tool.uuids import COMMAND, RESPONSE, SERVICE

HOOD = bytes.fromhex("0605040302c1")
OTHER = bytes.fromhex("aabbccddeeff")
OUT, IN, EVENT = trace.ACL_SENT, trace.ACL_RECEIVED, trace.HCI_EVENT


def le(text):
    return uuid.UUID(text).bytes[::-1]


def advert():
    data = b"\x11\x07" + le(SERVICE)
    body = b"\x02\x01\x00\x00" + HOOD + bytes([len(data)]) + data + b"\xb0"
    return EVENT, b"\x3e" + bytes([len(body)]) + body


def connected(handle, address):
    body = b"\x01\x00" + struct.pack("<H", handle) + b"\x00\x00" + address + bytes(7)
    return EVENT, b"\x3e" + bytes([len(body)]) + body


def disconnected(handle):
    return EVENT, b"\x05\x04\x00" + struct.pack("<H", handle) + b"\x13"


def pdu(kind, handle, data):
    body = struct.pack("<HH", len(data), 4) + data
    return kind, struct.pack("<HH", handle | 0x2000, len(body)) + body


def discovery(handle):
    entries = b"".join(
        struct.pack("<HBH", decl, props, value) + le(text)
        for decl, props, value, text in ((0x10, 0x0C, 0x11, COMMAND), (0x12, 0x12, 0x13, RESPONSE))
    )
    return [
        pdu(OUT, handle, b"\x08\x01\x00\xff\xff\x03\x28"),
        pdu(IN, handle, b"\x09\x15" + entries),
    ]


def records(items):
    return [trace.Record(100.0 + i, kind, data) for i, (kind, data) in enumerate(items)]


def as_pklg(recs):
    return b"".join(
        struct.pack(">IIIB", 9 + len(r.data), int(r.time), 0, r.kind) + r.data for r in recs
    )


def as_pcap(recs):
    out = struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 201)
    for r in recs:
        packet = struct.pack(">IB", int(r.kind != OUT), 4 if r.kind == EVENT else 2) + r.data
        out += struct.pack("<IIII", int(r.time), 0, len(packet), len(packet)) + packet
    return out


@pytest.mark.parametrize("encode", [as_pklg, as_pcap])
def test_both_formats_round_trip_and_tolerate_a_cut_tail(encode):
    recs = records([advert(), connected(0x40, HOOD), *discovery(0x40)])
    assert trace.parse(encode(recs)) == recs
    assert trace.parse(encode(recs)[:-3]) == recs[:-1]


def test_garbage_is_rejected():
    with pytest.raises(ValueError):
        trace.parse(b"\x00\x00\x00\x01garbage")


def test_only_the_hood_is_selected_and_named():
    connections = att.analyse(
        records(
            [
                advert(),
                connected(0x41, OTHER),
                pdu(OUT, 0x41, b"\x52\x11\x00\x99"),
                connected(0x40, HOOD),
                *discovery(0x40),
                pdu(OUT, 0x40, b"\x52\x11\x00\x01\x02"),
                pdu(IN, 0x40, b"\x1b\x13\x00\xdf"),
            ]
        )
    )
    (hood,) = att.find_hood(connections)
    rows = timeline.build([hood], hood.uuids, [], 0)
    assert [(row.operation, row.uuid, row.value) for row in rows] == [
        ("write-no-response", COMMAND, "0102"),
        ("notify", RESPONSE, "df"),
    ]


def test_hood_is_recognised_by_address_when_the_phone_skips_discovery():
    connections = att.analyse(
        records([advert(), connected(0x40, HOOD), pdu(OUT, 0x40, b"\x52\x11\x00\x01")])
    )
    assert [c.is_hood for c in connections] == [True]
    assert connections[0].operations[0].uuid is None


def test_fragmented_write_is_reassembled():
    kind, packet = pdu(OUT, 0x40, b"\x12\x11\x00" + bytes(range(30)))
    body = packet[4:]
    first = struct.pack("<HH", 0x0040, 10) + body[:10]
    rest = struct.pack("<HH", 0x1040, len(body) - 10) + body[10:]
    (connection,) = att.analyse(records([(kind, first), (kind, rest)]))
    assert connection.operations[0].value == bytes(range(30))


def test_reused_handle_after_disconnect_is_a_new_connection():
    connections = att.analyse(
        records([connected(0x40, HOOD), disconnected(0x40), connected(0x40, OTHER)])
    )
    assert len(connections) == 2


def test_truncated_pdu_does_not_stop_decoding():
    (connection,) = att.analyse(records([pdu(OUT, 0x40, b"\x12\x11"), pdu(IN, 0x40, b"\x1b\x13\x00\x01")]))
    assert [o.name for o in connection.operations] == ["undecoded", "notify"]


def test_actions_line_up_after_clock_correction():
    connections = att.analyse(records([connected(0x40, HOOD), pdu(OUT, 0x40, b"\x52\x11\x00\x01")]))
    actions = [{"time": 1100.5, "label": "light on"}]
    (row,) = timeline.build(connections, {}, actions, 1000.0)
    assert (row.time, row.action) == (1101.0, "light on")
    assert "== light on" in timeline.render([row])


def test_the_two_broadcast_blocks_are_kept_apart():
    class Advert:
        service_data = {}

        def __init__(self, value):
            self.manufacturer_data = {0xFFFF: bytes.fromhex(value)}

    # The hood broadcasts one block of 2 bytes and one of 27.
    long = live._advert(Advert("0000000000000000000000000000000000000000" "0000aabb010164"))
    assert live._advert(Advert("0000")).keys().isdisjoint(long.keys())


def test_changed_bytes():
    assert live.changed_bytes("aabb", "aabc") == "byte 1: bb -> bc"


def command(**changes):
    row = timeline.Row(
        time=1.0, connection=0, direction="phone->hood", operation="write-no-response",
        handle=0x11, uuid=COMMAND, value="01", action="x",
    )
    return replace(row, **changes)


def save_rows(folder, *rows):
    (folder / "hood.json").write_text(json.dumps({"operations": [asdict(row) for row in rows]}))


@pytest.mark.parametrize("bad", [{"uuid": RESPONSE}, {"direction": "hood->phone"}, {"operation": "read"}])
def test_replay_refuses_anything_but_command_writes(bad, monkeypatch):
    monkeypatch.setattr(live, "_connected", lambda: pytest.fail("connected"))
    with pytest.raises(SystemExit):
        asyncio.run(live.replay([command(), command(**bad)]))


def test_replay_writes_each_command_the_way_it_was_captured(monkeypatch):
    sent = []

    class Client:
        async def start_notify(self, *_):
            pass

        async def write_gatt_char(self, uuid_, payload, response):
            sent.append((uuid_, payload, response))

    @asynccontextmanager
    async def connected_client():
        yield Client()

    monkeypatch.setattr(live, "_connected", connected_client)
    asyncio.run(live.replay([command(value="0102"), command(operation="write")], listen=0))
    assert sent == [(COMMAND, b"\x01\x02", False), (COMMAND, b"\x01", True)]


def test_replay_sends_nothing_without_a_yes(tmp_path, monkeypatch):
    save_rows(tmp_path, command())
    monkeypatch.setattr("builtins.input", lambda _: "y")
    monkeypatch.setattr(live, "replay", lambda *_: pytest.fail("sent"))
    monkeypatch.setattr("sys.argv", ["hood", "replay", str(tmp_path), "0"])
    assert cli.main() == 1


def test_a_later_capture_without_discovery_uses_the_remembered_layout(tmp_path, capsys):
    status_request = b"\x52\x11\x00" + bytes.fromhex("00aabb01010000")
    recs = records([connected(0x40, HOOD), pdu(OUT, 0x40, status_request), pdu(OUT, 0x41, b"\x52\x11\x00\x01")])
    target = tmp_path / "one"
    target.mkdir()
    (target / "raw.pcap").write_bytes(as_pcap(recs))
    (target / "session.json").write_text(json.dumps({"clock_offset": 0, "actions": []}))
    (tmp_path / "gatt.json").write_text(json.dumps([{"handle": 0x11, "uuid": COMMAND}]))
    args = cli.argparse.Namespace(capture=target, connection=None, gatt=None)
    assert cli.decode(args) == 0
    (row,) = json.loads((target / "hood.json").read_text())["operations"]
    assert row["uuid"] == COMMAND


STATUS_REQUEST = b"\x52\x11\x00" + bytes.fromhex("00aabb01010000")


def decoded(target, items, gatt=None):
    """Decode a capture of `items`. Returns the names of the characteristics used."""
    target.mkdir()
    (target / "raw.pcap").write_bytes(as_pcap(records(items)))
    (target / "session.json").write_text(json.dumps({"clock_offset": 0, "actions": []}))
    assert cli.decode(cli.argparse.Namespace(capture=target, connection=None, gatt=gatt)) == 0
    return [row["uuid"] for row in json.loads((target / "hood.json").read_text())["operations"]]


def test_the_layout_is_learned_from_the_first_capture_that_has_it(tmp_path):
    without = [advert(), connected(0x40, HOOD), pdu(OUT, 0x40, STATUS_REQUEST)]
    complete = [advert(), connected(0x40, HOOD), *discovery(0x40), pdu(OUT, 0x40, STATUS_REQUEST)]
    assert decoded(tmp_path / "1", without) == [None]
    assert decoded(tmp_path / "2", complete) == [COMMAND]
    assert decoded(tmp_path / "3", without) == [COMMAND]


def test_a_layout_without_the_command_characteristic_is_not_final(tmp_path):
    descriptor = [pdu(OUT, 0x40, b"\x04\x14\x00\x14\x00"), pdu(IN, 0x40, b"\x05\x01\x14\x00\x02\x29")]
    complete = [advert(), connected(0x40, HOOD), *discovery(0x40), pdu(OUT, 0x40, STATUS_REQUEST)]
    assert decoded(tmp_path / "1", [advert(), connected(0x40, HOOD), *descriptor, pdu(OUT, 0x40, STATUS_REQUEST)]) == [None]
    decoded(tmp_path / "2", complete)
    assert decoded(tmp_path / "3", [advert(), connected(0x40, HOOD), pdu(OUT, 0x40, STATUS_REQUEST)]) == [COMMAND]


def test_a_layout_saved_by_inspect_is_left_alone(tmp_path):
    saved = json.dumps([{"handle": 0x11, "uuid": COMMAND, "properties": ["write"], "value": None}])
    (tmp_path / "gatt.json").write_text(saved)
    decoded(tmp_path / "1", [advert(), connected(0x40, HOOD), *discovery(0x40)])
    assert (tmp_path / "gatt.json").read_text() == saved


def test_a_mistyped_layout_file_is_not_ignored(tmp_path):
    with pytest.raises(FileNotFoundError):
        decoded(tmp_path / "1", [advert(), connected(0x40, HOOD)], gatt=tmp_path / "typo.json")


def test_the_status_request_is_enough_to_recognise_the_hood(tmp_path):
    others = pdu(OUT, 0x41, b"\x52\x11\x00\x01")
    assert decoded(tmp_path / "1", [pdu(OUT, 0x40, STATUS_REQUEST), others]) == [None]


def test_replay_with_yes_sends_exactly_the_chosen_writes(tmp_path, monkeypatch):
    save_rows(tmp_path, *(command(index=i, value=v) for i, v in enumerate(("01", "02", "03"))))
    sent = []

    async def fake_replay(writes):
        sent.extend(write.value for write in writes)

    monkeypatch.setattr(live, "replay", fake_replay)
    monkeypatch.setattr("sys.argv", ["hood", "replay", str(tmp_path), "0", "2", "--yes"])
    assert cli.main() == 0
    assert sent == ["01", "03"]
