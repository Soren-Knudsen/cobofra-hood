"""Rebuild GATT operations, per Bluetooth connection, from HCI records."""

from __future__ import annotations

import struct
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field

from .trace import ACL_RECEIVED, ACL_SENT, HCI_EVENT, Record
from .uuids import SERVICE

_ATT_CID = 0x0004
_SERVICE_ON_AIR = uuid.UUID(SERVICE).bytes[::-1]


@dataclass
class Operation:
    time: float
    direction: str  # "phone->hood" or "hood->phone"
    name: str
    handle: int | None
    value: bytes
    uuid: str | None = None


@dataclass
class Connection:
    index: int
    handle: int
    address: str | None = None
    advertised_hood: bool = False
    uuids: dict[int, str] = field(default_factory=dict)
    operations: list[Operation] = field(default_factory=list)
    _partial: dict[str, bytes] = field(default_factory=dict)
    _pending: tuple[str, int | None, str | None] = ("", None, None)

    @property
    def is_hood(self) -> bool:
        return self.advertised_hood or any(u.startswith("a0e4000") for u in self.uuids.values())


def find_hood(connections: list[Connection]) -> list[Connection]:
    """The hood's connections, or none when that is unclear.

    A phone that knows the hood skips discovery, and the broadcast can be missing
    too. A single connection with the hood's status request is then the hood.
    """
    certain = [c for c in connections if c.is_hood]
    likely = [c for c in connections if _asked_for_status(c)]
    return certain or (likely if len(likely) == 1 else [])


def _asked_for_status(connection: Connection) -> bool:
    """Look for the status request: 00, two pairing bytes, 01 01 00 00."""
    return any(
        op.name == "write-no-response" and len(op.value) == 7 and op.value[0] == 0 and op.value[3:] == b"\x01\x01\x00\x00"
        for op in connection.operations
    )


def _uuid(raw: bytes) -> str:
    if len(raw) == 2:
        return f"0000{struct.unpack('<H', raw)[0]:04x}-0000-1000-8000-00805f9b34fb"
    return str(uuid.UUID(bytes=raw[::-1]))


def _address(raw: bytes) -> str:
    return ":".join(f"{b:02X}" for b in raw[::-1])


def analyse(records: Iterable[Record]) -> list[Connection]:
    connections: list[Connection] = []
    live: dict[int, Connection] = {}
    hood_addresses: set[str] = set()

    def open_connection(handle: int, address: str | None) -> Connection:
        connection = Connection(len(connections), handle, address)
        connections.append(connection)
        live[handle] = connection
        return connection

    for record in records:
        if record.kind == HCI_EVENT:
            _event(record.data, live, hood_addresses, open_connection)
        elif record.kind in (ACL_SENT, ACL_RECEIVED) and len(record.data) >= 4:
            flags, length = struct.unpack_from("<HH", record.data)
            handle = flags & 0x0FFF
            connection = live.get(handle) or open_connection(handle, None)
            direction = "phone->hood" if record.kind == ACL_SENT else "hood->phone"
            body = record.data[4 : 4 + length]
            if (flags >> 12) & 0b11 == 0b01:
                body = connection._partial.pop(direction, b"") + body
            if len(body) < 4:
                continue
            size, channel = struct.unpack_from("<HH", body)
            if len(body) < 4 + size:
                connection._partial[direction] = body
            elif channel == _ATT_CID and size:
                _att(connection, record.time, direction, body[4 : 4 + size])

    for connection in connections:
        connection.advertised_hood = connection.address in hood_addresses
    return connections


def _event(data, live, hood_addresses, open_connection) -> None:
    if len(data) < 3:
        return
    code, body = data[0], data[2:]
    if code == 0x05 and len(body) >= 3:  # disconnection complete
        live.pop(struct.unpack_from("<H", body, 1)[0] & 0x0FFF, None)
    elif code == 0x3E:
        kind = body[0]
        if kind in (0x01, 0x0A, 0x29) and len(body) >= 12 and body[1] == 0:
            handle = struct.unpack_from("<H", body, 2)[0] & 0x0FFF
            open_connection(handle, _address(body[6:12]))
        elif kind in (0x02, 0x0D) and body[1] == 1 and _SERVICE_ON_AIR in body:
            start = 4 if kind == 0x02 else 5
            hood_addresses.add(_address(body[start : start + 6]))


def _att(connection: Connection, time: float, direction: str, pdu: bytes) -> None:
    code, body = pdu[0], pdu[1:]

    def add(name: str, handle: int | None, value: bytes = b"", uuid_: str | None = None) -> None:
        connection.operations.append(Operation(time, direction, name, handle, value, uuid_))

    def u16(offset: int = 0) -> int:
        return struct.unpack_from("<H", body, offset)[0]

    try:
        if code in (0x12, 0x52):
            add("write" if code == 0x12 else "write-no-response", u16(), body[2:])
            if code == 0x12:
                connection._pending = ("write", u16(), None)
        elif code == 0x13:
            add("write-ok", connection._pending[1])
        elif code in (0x1B, 0x1D):
            add("notify" if code == 0x1B else "indicate", u16(), body[2:])
        elif code in (0x0A, 0x0C):
            add("read", u16())
            connection._pending = ("read", u16(), None)
        elif code in (0x0B, 0x0D):
            add("read-value", connection._pending[1], body)
        elif code == 0x01:
            # "Attribute not found" is how every discovery ends.
            if body[3] != 0x0A:
                add("error", u16(1), bytes([body[0], body[3]]))
        elif code == 0x08:
            connection._pending = ("by-type", None, _uuid(body[4:]))
        elif code == 0x09:
            _read_by_type(connection, body, add)
        elif code == 0x05:
            step = 4 if body[0] == 1 else 18
            for at in range(1, len(body) - step + 1, step):
                connection.uuids.setdefault(u16(at), _uuid(body[at + 2 : at + step]))
    except (IndexError, struct.error, ValueError):
        add("undecoded", None, pdu)


def _read_by_type(connection: Connection, body: bytes, add) -> None:
    step, wanted = body[0], connection._pending[2]
    if step < 2:
        raise ValueError("bad entry size")
    for at in range(1, len(body) - step + 1, step):
        entry = body[at : at + step]
        handle = struct.unpack_from("<H", entry)[0]
        if wanted and wanted.startswith("00002803"):  # characteristic declaration
            connection.uuids[struct.unpack_from("<H", entry, 3)[0]] = _uuid(entry[5:])
        elif wanted and wanted.startswith("00002802"):  # included service
            continue
        else:
            if wanted:
                connection.uuids.setdefault(handle, wanted)
            add("read-value", handle, entry[2:], wanted)
