#!/usr/bin/env python3
"""
thermal_guard.py - Linux thermal watchdog.

Powers the machine off if the CPU stays at or above a temperature limit
for a continuous period (default: 90 C for 120 seconds).

Reads temperatures straight from /sys/class/hwmon, so it needs no extra
packages. Works with AMD (k10temp) and Intel (coretemp), with a fallback
to /sys/class/thermal.

Usage:
    python3 thermal_guard.py --dry-run          # test, never powers off
    sudo python3 thermal_guard.py               # real thing
    python3 thermal_guard.py --limit 85 --seconds 90 --dry-run
"""

import argparse
import glob
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime

CPU_SENSOR_NAMES = ("k10temp", "coretemp", "zenpower", "cpu_thermal")


def log(msg):
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


def read_int(path):
    try:
        with open(path) as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return None


def read_text(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def find_cpu_temp_files():
    """Return a list of temp*_input files that belong to the CPU."""
    files = []
    for hwmon in glob.glob("/sys/class/hwmon/hwmon*"):
        if read_text(os.path.join(hwmon, "name")) in CPU_SENSOR_NAMES:
            files.extend(glob.glob(os.path.join(hwmon, "temp*_input")))
    if files:
        return files

    # Fallback: generic thermal zones that look like CPU sensors
    for zone in glob.glob("/sys/class/thermal/thermal_zone*"):
        ztype = (read_text(os.path.join(zone, "type")) or "").lower()
        if any(k in ztype for k in ("x86_pkg", "cpu", "k10", "soc")):
            files.append(os.path.join(zone, "temp"))
    return files


def get_cpu_temp(files):
    """Hottest CPU reading in Celsius, or None if unreadable."""
    temps = []
    for f in files:
        raw = read_int(f)
        if raw is not None:
            temps.append(raw / 1000.0)
    return max(temps) if temps else None


def power_off(dry_run):
    msg = "THERMAL GUARD: CPU overheated, powering off now."
    log(msg)
    if shutil.which("wall"):
        subprocess.run(["wall", msg], check=False)
    if dry_run:
        log("Dry run: not powering off.")
        return
    if os.geteuid() != 0:
        log("Not root: cannot power off. Run with sudo.")
        return
    # systemctl poweroff does a clean shutdown (unmounts disks, etc.)
    if shutil.which("systemctl"):
        subprocess.run(["systemctl", "poweroff"], check=False)
    else:
        subprocess.run(["shutdown", "-h", "now"], check=False)


def main():
    p = argparse.ArgumentParser(description="Power off if CPU stays too hot.")
    p.add_argument("--limit", type=float, default=90.0,
                   help="temperature limit in C (default 90)")
    p.add_argument("--seconds", type=int, default=120,
                   help="how long it must stay at/above the limit (default 120)")
    p.add_argument("--interval", type=int, default=5,
                   help="seconds between checks (default 5)")
    p.add_argument("--hysteresis", type=float, default=3.0,
                   help="must drop this many C below limit to reset the timer "
                        "(default 3), so a brief dip does not hide a real problem")
    p.add_argument("--dry-run", action="store_true",
                   help="log everything but never power off")
    args = p.parse_args()

    files = find_cpu_temp_files()
    if not files:
        log("No CPU temperature sensor found. Exiting.")
        sys.exit(1)

    log(f"Watching {len(files)} sensor file(s). "
        f"Limit {args.limit} C for {args.seconds}s"
        f"{' [DRY RUN]' if args.dry_run else ''}")

    hot_since = None
    warned = False
    fail_count = 0

    while True:
        temp = get_cpu_temp(files)

        if temp is None:
            fail_count += 1
            log("Could not read temperature.")
            # If the sensor keeps failing, fail safe by continuing to watch,
            # but do not power off on missing data.
            if fail_count >= 12:
                log("Sensor unreadable for too long. Exiting.")
                sys.exit(2)
            time.sleep(args.interval)
            continue
        fail_count = 0

        now = time.monotonic()

        if temp >= args.limit:
            if hot_since is None:
                hot_since = now
                warned = False
                log(f"{temp:.1f} C: at/above limit, timer started.")
            elapsed = now - hot_since
            if elapsed >= args.seconds:
                log(f"{temp:.1f} C: hot for {elapsed:.0f}s. Limit reached.")
                power_off(args.dry_run)
                if args.dry_run:
                    hot_since = None  # keep running in dry-run mode
                else:
                    return
            elif elapsed >= args.seconds / 2 and not warned:
                msg = (f"THERMAL GUARD: {temp:.1f} C for {elapsed:.0f}s. "
                       f"Powering off in {args.seconds - elapsed:.0f}s "
                       f"unless it cools down.")
                log(msg)
                if shutil.which("wall"):
                    subprocess.run(["wall", msg], check=False)
                warned = True
        elif hot_since is not None and temp < args.limit - args.hysteresis:
            log(f"{temp:.1f} C: cooled down, timer reset.")
            hot_since = None
            warned = False

        time.sleep(args.interval)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        log("Stopped by user.")
