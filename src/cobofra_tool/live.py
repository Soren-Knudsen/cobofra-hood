"""Talk to the hood directly from this computer."""

from __future__ import annotations

import asyncio
import json
import time
from contextlib import asynccontextmanager
from pathlib import Path

from bleak import BleakClient, BleakScanner
from bleak.exc import BleakError

from .uuids import COMMAND, RESPONSE, SERVICE


def is_hood(device, adv) -> bool:
    name = (adv.local_name or device.name or "").lower()
    return "cobofra" in name or SERVICE in (u.lower() for u in adv.service_uuids)


def _advert(adv) -> dict[str, str]:
    """Broadcast blocks by name.

    The hood sends a 2-byte and a 27-byte block under the same manufacturer
    id, so the length is part of the name. Otherwise they look like changes.
    """
    blocks = [(f"manufacturer 0x{k:04x}", v) for k, v in adv.manufacturer_data.items()]
    blocks += [(f"service {k[:8]}", v) for k, v in adv.service_data.items()]
    return {f"{name} ({len(v)} bytes)": v.hex() for name, v in blocks}


def changed_bytes(old: str, new: str) -> str:
    a, b = bytes.fromhex(old), bytes.fromhex(new)
    return ", ".join(f"byte {i}: {x:02x} -> {y:02x}" for i, (x, y) in enumerate(zip(a, b)) if x != y)


async def watch(seconds: float) -> None:
    """Print the hood's broadcast, then every change to it. Never connects."""
    last: dict[str, dict[str, str]] = {}
    heard, signal = 0, []
    start = time.time()

    def on_advert(device, adv) -> None:
        nonlocal heard
        if not is_hood(device, adv):
            return
        heard += 1
        signal.append(adv.rssi)
        before = last.setdefault(device.address, {})
        for key, value in _advert(adv).items():
            if key not in before:
                print(f"{time.time() - start:7.1f}s  {adv.rssi} dBm  {key}: {bytes.fromhex(value).hex(' ')}")
            elif before[key] != value:
                print(f"{time.time() - start:7.1f}s  {adv.rssi} dBm  {key}: {changed_bytes(before[key], value)}")
            before[key] = value

    print(f"Listening for {seconds:.0f} seconds. Nothing is sent to the hood.")
    async with BleakScanner(on_advert):
        await asyncio.sleep(seconds)
    if heard:
        print(f"Heard {heard} broadcasts, signal {min(signal)} to {max(signal)} dBm.")
    else:
        print("Did not hear the hood. Move closer, and close MY HOOD and nRF Connect.")


async def _find():
    device = await BleakScanner.find_device_by_filter(is_hood, timeout=30)
    if device is None:
        raise SystemExit("Did not hear the hood. Move closer, and close MY HOOD and nRF Connect.")
    return device


@asynccontextmanager
async def _connected():
    device = await _find()
    print("Found the hood, connecting...")
    client = BleakClient(device, timeout=30)
    try:
        await client.connect()
    except (TimeoutError, BleakError) as error:
        reason = str(error) or "no answer within 30 seconds"
        raise SystemExit(f"Could not connect: {reason}. Move closer to the hood and try again.") from None
    try:
        yield client
    finally:
        await client.disconnect()


async def inspect(seconds: float, output: Path | None) -> None:
    """List services, read readable values, listen for notifications. No commands."""
    async with _connected() as client:
        found = []
        for service in client.services:
            print(f"\nservice {service.uuid}")
            for char in service.characteristics:
                value = None
                if "read" in char.properties:
                    try:
                        value = (await client.read_gatt_char(char)).hex()
                    except Exception as error:  # one unreadable value must not end the listing
                        value = f"error: {error}"
                print(f"  0x{char.handle:04x} {char.uuid}  {','.join(char.properties)}  {value or ''}")
                found.append({"handle": char.handle, "uuid": char.uuid, "properties": list(char.properties), "value": value})
        if output:
            output.write_text(json.dumps(found, indent=2))
        start = time.time()
        await client.start_notify(
            RESPONSE, lambda _, data: print(f"{time.time() - start:7.1f}s  notify {bytes(data).hex(' ')}")
        )
        print(f"\nListening for {seconds:.0f} seconds. Use the physical remote now.")
        await asyncio.sleep(seconds)


async def replay(writes: list[dict], listen: float = 5) -> None:
    """Send captured writes in order, unchanged, and show what comes back."""
    if any(w["uuid"] != COMMAND or w["direction"] != "phone->hood" for w in writes):
        raise SystemExit("Only captured writes to the command characteristic can be replayed.")
    async with _connected() as client:
        start = time.time()

        def show(_, data) -> None:
            print(f"{time.time() - start:7.2f}s <- {bytes(data).hex(' ')}")

        await client.start_notify(RESPONSE, show)
        for write in writes:
            payload = bytes.fromhex(write["value"])
            print(f"{time.time() - start:7.2f}s -> {payload.hex(' ')}")
            await client.write_gatt_char(COMMAND, payload, response=write["operation"] == "write")
            await asyncio.sleep(0.5)
        await asyncio.sleep(listen)
