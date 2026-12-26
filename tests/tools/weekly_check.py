from __future__ import annotations

import argparse
import os
import plistlib
import shutil
import subprocess
import sys
import time
from pathlib import Path

from tests.tools.artist_photos import OUTDATED
from tests.tools.yetracker_diff import NOT_CHECKED

ROOT = Path(__file__).resolve().parents[2]
LABEL = "eu.safko.leaksheet.weekly-check"
AGENT = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
LOG = Path.home() / "Library" / "Logs" / "leaksheet-weekly-check.log"
SUNDAY_AT_ELEVEN = {"Weekday": 0, "Hour": 11, "Minute": 0}
TIMED_OUT = 124
CHECKS = {
    "accuracy": [sys.executable, "-m", "pytest", "-q", "-m", "accuracy"],
    "live": [sys.executable, "-m", "pytest", "-q", "-m", "live and not slow"],
    "yetracker": [sys.executable, "tests/tools/yetracker_diff.py", "--fail-under", "95"],
    "photos": [sys.executable, "-m", "tests.tools.artist_photos", "--check"],
}


def run(checks: dict[str, list[str]], log: Path, timeout: float = 1800) -> dict[str, int]:
    deadline = time.monotonic() + timeout
    parts = {name: log.with_suffix(f".{name}.part") for name in checks}
    running = {}
    for name, command in checks.items():
        with parts[name].open("w") as out:
            running[name] = subprocess.Popen(command, cwd=ROOT, stdout=out, stderr=subprocess.STDOUT)
    codes = {}
    for name, process in running.items():
        try:
            codes[name] = process.wait(max(0.1, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            codes[name] = TIMED_OUT
    log.write_text("".join(f"== {name}: exit {codes[name]}\n{part.read_text()}\n" for name, part in parts.items()))
    for part in parts.values():
        part.unlink()
    return codes


def _failed(code: int) -> bool:
    return code not in (0, NOT_CHECKED, OUTDATED)


def summary(codes: dict[str, int]) -> str:
    good = ", ".join(n for n, c in codes.items() if c == 0)
    unchecked = ", ".join(n for n, c in codes.items() if c == NOT_CHECKED)
    outdated = ", ".join(n for n, c in codes.items() if c == OUTDATED)
    failed = ", ".join(n for n, c in codes.items() if _failed(c))
    if not failed and not unchecked and not outdated:
        return f"All good: {good}"
    parts = [("FAILED", failed), ("Not checked", unchecked), ("Needs an update", outdated), ("Good", good)]
    return ". ".join(f"{label}: {names}" for label, names in parts if names)


def notify(text: str) -> None:
    script = ["on run argv", "display notification (item 1 of argv) with title (item 2 of argv)", "end run"]
    lines = [part for line in script for part in ("-e", line)]
    subprocess.run(["osascript", *lines, text, "LeakSheet parser check"], check=False)


def install() -> None:
    AGENT.parent.mkdir(parents=True, exist_ok=True)
    AGENT.write_bytes(plistlib.dumps({
        "Label": LABEL,
        "ProgramArguments": [shutil.which("uv") or "uv", "run", "python", "-m", "tests.tools.weekly_check"],
        "WorkingDirectory": str(ROOT),
        "StartCalendarInterval": SUNDAY_AT_ELEVEN,
        "StandardErrorPath": str(LOG.with_suffix(".err")),
    }))
    domain = f"gui/{os.getuid()}"
    subprocess.run(["launchctl", "bootout", f"{domain}/{LABEL}"], check=False, capture_output=True)
    subprocess.run(["launchctl", "bootstrap", domain, str(AGENT)], check=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check the parser against the local corpus, live trackers and yetracker.cc, look for trackers without a photo, then notify.",
        epilog=f"--install runs it every Sunday at 11:00. Stop it: launchctl bootout gui/$(id -u)/{LABEL}",
    )
    parser.add_argument("--install", action="store_true", help="schedule the weekly run on this Mac")
    if parser.parse_args(argv).install:
        install()
        print(f"scheduled: {AGENT}")
        return 0
    codes = run(CHECKS, LOG)
    text = summary(codes)
    print(f"{text}\n{LOG}")
    notify(text)
    return int(any(map(_failed, codes.values())))


if __name__ == "__main__":
    sys.exit(main())
