"""Guided capture of the iPhone's Bluetooth traffic while MY HOOD is used."""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path

from . import att, trace

STEPS = [
    ("connect", "Open MY HOOD and wait until it shows the hood as connected"),
    ("all off", "Turn everything off in the app (light and fan)"),
    ("light on", "Turn the light ON"),
    ("light off", "Turn the light OFF"),
    ("light on again", "Turn the light ON once more"),
    ("light off again", "Turn the light OFF once more"),
    ("fan on", "Turn the fan ON"),
    ("speed up 1", "Go one speed UP"),
    ("speed up 2", "Go one speed UP again (skip if already at the top)"),
    ("speed up 3", "Go one speed UP again (skip if already at the top)"),
    ("speed down", "Go one speed DOWN"),
    ("fan off", "Turn the fan OFF"),
    ("timer on", "Start the timer in the app (skip if there is none)"),
    ("timer off", "Stop the timer again (skip if you skipped the last one)"),
    ("remote light on", "Keep the app open. On the PHYSICAL REMOTE, turn the light on"),
    ("remote light off", "On the PHYSICAL REMOTE, turn the light off"),
    ("remote fan on", "On the PHYSICAL REMOTE, turn the fan on"),
    ("remote fan off", "On the PHYSICAL REMOTE, turn the fan off"),
]

PROFILE_HELP = """\
No Bluetooth packets arrived from the iPhone. Check that:
  1. the iPhone is connected by cable, unlocked, and trusts this Mac
  2. Apple's Bluetooth logging profile is installed on the iPhone:
     https://developer.apple.com/bug-reporting/profiles-and-logs/?name=bluetooth
     (then Settings > General > VPN & Device Management, and restart the phone)"""


def run(folder: Path, udid: str | None = None) -> Path | None:
    tool = shutil.which("idevicebtlogger")
    if not tool:
        print("idevicebtlogger is missing. Install it with: brew install libimobiledevice")
        return None
    if not udid:
        found = subprocess.run(["idevice_id", "-l"], capture_output=True, text=True).stdout.split()
        if len(found) != 1:
            print("Connect exactly one iPhone by cable." if not found else "Pass --udid; several devices found.")
            return None
        udid = found[0]

    target = folder / datetime.now().strftime("%Y-%m-%d-%H%M%S")
    target.mkdir(parents=True)
    raw = target / "raw.pcap"
    log = (target / "logger.log").open("w")
    logger = subprocess.Popen(
        [tool, "-u", udid, "-f", "pcap", str(raw)], stdout=log, stderr=log, start_new_session=True
    )
    actions: list[dict] = []
    offset = None
    try:
        offset = _wait_for_packets(raw, logger)
        if offset is None:
            print(PROFILE_HELP)
            print(f"\nLogger output: {(target / 'logger.log').read_text().strip() or '(none)'}")
            return None
        print("\nCapturing. For each step: press Enter FIRST, then do it, then wait 3 seconds.")
        print("Type s to skip a step, or q to finish early.\n")
        for number, (label, text) in enumerate(STEPS, 1):
            answer = input(f"[{number}/{len(STEPS)}] {text}  > ").strip().lower()
            if answer == "q":
                break
            if answer != "s":
                actions.append({"time": time.time(), "label": label})
                time.sleep(3)
        print("Finishing...")
        time.sleep(2)
    except (KeyboardInterrupt, EOFError):
        print("\nStopped early; keeping what was captured.")
    finally:
        logger.terminate()
        try:
            logger.wait(timeout=5)
        except subprocess.TimeoutExpired:
            logger.kill()
        log.close()
    if offset is None:
        return None
    (target / "session.json").write_text(
        json.dumps({"clock_offset": offset, "actions": actions}, indent=2)
    )
    return target


def _wait_for_packets(raw: Path, logger: subprocess.Popen, timeout: float = 20) -> float | None:
    """Wait for live traffic, and measure how far the phone's clock is off."""
    print("Waiting for Bluetooth traffic from the iPhone...")
    offset, seen, first = None, 0, None
    deadline = time.time() + timeout
    while time.time() < deadline and logger.poll() is None:
        records = trace.parse(raw.read_bytes()) if raw.exists() else []
        now = time.time()
        for record in records[seen:]:
            lag = now - record.time
            offset = lag if offset is None else min(offset, lag)
            first = first or now
        seen = len(records)
        if first and now - first > 3:
            print(f"OK: {seen} packets so far.")
            return offset
        time.sleep(0.05)
    return offset


def load(target: Path) -> tuple[list[att.Connection], dict]:
    session = json.loads((target / "session.json").read_text())
    return att.analyse(trace.parse((target / "raw.pcap").read_bytes())), session
