"""Reader for Bluetooth traces: pcap (what `hood capture` writes) and PacketLogger."""

from __future__ import annotations

import struct
from dataclasses import dataclass

HCI_COMMAND = 0x00
HCI_EVENT = 0x01
ACL_SENT = 0x02
ACL_RECEIVED = 0x03

_MAX_RECORD = 1 << 20
_PCAP_ORDERS = {b"\xd4\xc3\xb2\xa1": "<", b"\xa1\xb2\xc3\xd4": ">"}
_H4_WITH_DIRECTION = 201


@dataclass(frozen=True)
class Record:
    time: float
    kind: int
    data: bytes


def parse(blob: bytes) -> list[Record]:
    """Return the complete records.

    A trace that is still being written can end inside a record, so a short
    tail is left unread.
    """
    if blob[:4] in _PCAP_ORDERS:
        return _parse_pcap(blob)
    return _parse_pklg(blob)


def _parse_pcap(blob: bytes) -> list[Record]:
    order = _PCAP_ORDERS[blob[:4]]
    if len(blob) < 24:
        return []
    link = struct.unpack_from(order + "I", blob, 20)[0]
    if link != _H4_WITH_DIRECTION:
        raise ValueError(f"unsupported pcap link type {link}")
    records: list[Record] = []
    pos = 24
    while pos + 16 <= len(blob):
        seconds, micros, size, _ = struct.unpack_from(order + "IIII", blob, pos)
        packet = blob[pos + 16 : pos + 16 + size]
        if len(packet) < size:
            break
        pos += 16 + size
        if size < 5:
            continue
        received, h4 = struct.unpack_from(">IB", packet)
        kind = {2: ACL_RECEIVED if received else ACL_SENT, 4: HCI_EVENT}.get(h4, HCI_COMMAND)
        records.append(Record(seconds + micros / 1e6, kind, packet[5:]))
    return records


def _parse_pklg(blob: bytes) -> list[Record]:
    records: list[Record] = []
    pos = 0
    while pos + 4 <= len(blob):
        order = ">" if struct.unpack_from(">I", blob, pos)[0] < _MAX_RECORD else "<"
        length = struct.unpack_from(order + "I", blob, pos)[0]
        if not 9 <= length < _MAX_RECORD:
            raise ValueError(f"not a PacketLogger record at byte {pos}")
        if pos + 4 + length > len(blob):
            break
        seconds, micros = struct.unpack_from(order + "II", blob, pos + 4)
        records.append(
            Record(seconds + micros / 1e6, blob[pos + 12], blob[pos + 13 : pos + 4 + length])
        )
        pos += 4 + length
    return records
