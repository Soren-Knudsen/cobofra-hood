"""Turn a trace and the action log into one readable, hood-only document."""

from __future__ import annotations

from dataclasses import dataclass

from .att import Connection
from .uuids import COMMAND

SHORT = {
    "a0e40002": "COMMAND",
    "a0e40003": "RESPONSE",
    "00002902": "notify-switch",
}


@dataclass
class Row:
    """One operation in `hood.json`."""

    time: float
    connection: int
    direction: str
    operation: str
    handle: int | None
    uuid: str | None
    value: str
    index: int = 0
    action: str | None = None

    @property
    def is_command(self) -> bool:
        """Whether the app wrote this to the hood's command characteristic."""
        return (
            self.uuid == COMMAND
            and self.direction == "phone->hood"
            and self.operation in ("write", "write-no-response")
        )


def build(
    connections: list[Connection], layout: dict[int, str], actions: list[dict], clock_offset: float
) -> list[Row]:
    """Put the operations in order, next to the step they belong to.

    `layout` gives the characteristic behind each handle.
    `clock_offset` is the Mac's clock minus the phone's, in seconds.
    """
    rows = []
    for connection in connections:
        for op in connection.operations:
            rows.append(
                Row(
                    time=round(op.time + clock_offset, 6),
                    connection=connection.index,
                    direction=op.direction,
                    operation=op.name,
                    handle=op.handle,
                    uuid=layout.get(op.handle, op.uuid),
                    value=op.value.hex(),
                )
            )
    rows.sort(key=lambda row: row.time)
    for number, row in enumerate(rows):
        row.index = number
        done = [a["label"] for a in actions if a["time"] <= row.time]
        row.action = done[-1] if done else None
    return rows


def render(rows: list[Row]) -> str:
    lines, current, start = [], object(), None
    for row in rows:
        start = row.time if start is None else start
        if row.action != current:
            current = row.action
            lines.append(f"\n== {current or 'before the first step'}")
        name = SHORT.get((row.uuid or "")[:8]) or (row.uuid or "?")[:8]
        handle = f"0x{row.handle:04x}" if row.handle is not None else "-"
        arrow = "->" if row.direction == "phone->hood" else "<-"
        lines.append(
            f"  [{row.index:>4}] {row.time - start:9.3f}s {arrow} "
            f"{row.operation:<18}{handle:<8}{name:<15}{bytes.fromhex(row.value).hex(' ')}"
        )
    return "\n".join(lines).strip("\n")
