from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from . import att, capture, live, timeline


def select_hood(connections: list[att.Connection], wanted: int | None, gatt: Path | None):
    """Pick the hood's connections, or explain what to do when that is unclear."""
    if wanted is not None:
        chosen = [c for c in connections if c.index == wanted]
    else:
        chosen = [c for c in connections if c.is_hood]
    if gatt:
        known = {item["handle"]: item["uuid"] for item in json.loads(gatt.read_text())}
        for connection in chosen:
            connection.uuids = known | connection.uuids
            att.label(connection)
    return chosen


def decode(args) -> int:
    connections, session = capture.load(args.capture)
    # iPhones ask for the hood's layout only once, so later captures lack it.
    layout = args.capture.parent / "gatt.json"
    if args.gatt is None and layout.exists():
        args.gatt = layout
    if args.connection is None and args.gatt and not any(c.is_hood for c in connections):
        matches = [c.index for c in connections if att.looks_like_hood(c)]
        args.connection = matches[0] if len(matches) == 1 else None
    chosen = select_hood(connections, args.connection, args.gatt)
    if not chosen:
        print("Could not tell which connection is the hood. Connections in this trace:")
        for c in connections:
            writes = sum(op.name.startswith("write") for op in c.operations)
            print(f"  {c.index}: {len(c.operations)} operations, {writes} writes")
        print("Pick one with --connection N, and add --gatt from `hood inspect --save` if names are missing.")
        return 1
    if not layout.exists():
        names = {h: u for c in chosen for h, u in c.uuids.items()}
        layout.write_text(json.dumps([{"handle": h, "uuid": u} for h, u in names.items()], indent=2))
    document = timeline.build(chosen, session["actions"], session["clock_offset"])
    (args.capture / "hood.json").write_text(json.dumps(document, indent=2))
    text = timeline.render(document)
    (args.capture / "hood.txt").write_text(text + "\n")
    print(text)
    print(f"\nSaved hood-only data in {args.capture / 'hood.json'}")
    return 0


def replay(args) -> int:
    rows = json.loads((args.capture / "hood.json").read_text())["operations"]
    by_index = {row["index"]: row for row in rows}
    try:
        writes = [by_index[i] for i in args.index]
    except KeyError as missing:
        print(f"No operation {missing} in this capture.")
        return 1
    print("This will send to the hood, exactly as captured:")
    for write in writes:
        print(f"  [{write['index']}] {bytes.fromhex(write['value']).hex(' ')}   (seen at: {write['action']})")
    if not args.yes:
        answer = input("Is someone next to the hood, and should this be sent? Type yes: ")
        if answer.strip().lower() != "yes":
            print(f"Nothing sent: the answer was {answer!r}, not 'yes'. Add --yes to skip this question.")
            return 1
    asyncio.run(live.replay(writes))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="hood", description="Investigate a Cobofra Bluetooth cooker hood")
    commands = parser.add_subparsers(dest="command", required=True)

    p = commands.add_parser("watch", help="show the hood's broadcast and every change; never connects")
    p.add_argument("--seconds", type=float, default=60)
    p = commands.add_parser("inspect", help="connect, list services, listen; sends no commands")
    p.add_argument("--seconds", type=float, default=30)
    p.add_argument("--save", type=Path)
    p = commands.add_parser("capture", help="record MY HOOD on a cabled iPhone, step by step")
    p.add_argument("--folder", type=Path, default=Path("captures"))
    p.add_argument("--udid")
    p = commands.add_parser("decode", help="show the hood's traffic from a capture")
    p.add_argument("capture", type=Path)
    p.add_argument("--connection", type=int)
    p.add_argument("--gatt", type=Path)
    p = commands.add_parser("replay", help="send captured writes back to the hood, after asking")
    p.add_argument("capture", type=Path)
    p.add_argument("index", type=int, nargs="+", help="numbers in [brackets] from `hood decode`")
    p.add_argument("--yes", action="store_true", help="send without asking; only when someone is at the hood")
    args = parser.parse_args()

    if args.command == "watch":
        asyncio.run(live.watch(args.seconds))
    elif args.command == "inspect":
        asyncio.run(live.inspect(args.seconds, args.save))
    elif args.command == "capture":
        target = capture.run(args.folder, args.udid)
        if target is None:
            return 1
        print(f"\nSaved in {target}. Next: uv run hood decode {target}")
    elif args.command == "decode":
        return decode(args)
    elif args.command == "replay":
        return replay(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
