#!/usr/bin/env python3
"""
common.py - the shared look and helpers for Geoffrey's tools.

Colours (same palette as music3.py / ffmpeg.py), prompts, JSON config helpers
and LAN IP lookup. Pure stdlib. Import it as:   import common as cm

Colour constants are swapped in place by set_colour(), so always use them as
cm.CYN / cm.R - never `from common import CYN` (that would copy the old value).
"""

import json
import os
import shlex
import socket
import sys
from datetime import datetime

HOME = os.path.expanduser("~")

# ══════════════════════════════════════════════════════════
# COLOURS
# ══════════════════════════════════════════════════════════
_PALETTE = {"R": "\033[0m", "B": "\033[1m", "DIM": "\033[2m", "CYN": "\033[96m",
            "YLW": "\033[93m", "GRN": "\033[92m", "RED": "\033[91m", "WHT": "\033[97m",
            "BLU": "\033[94m", "MAG": "\033[95m"}
R = B = DIM = CYN = YLW = GRN = RED = WHT = BLU = MAG = ""


def set_colour(on):
    """Turn colours on/off everywhere (rewrites the module-level constants)."""
    g = globals()
    for name, code in _PALETTE.items():
        g[name] = code if on else ""


def _auto_colour():
    if os.environ.get("NO_COLOR") or not sys.stdout.isatty():
        return False
    if os.name == "nt":
        os.system("")          # wakes up ANSI colours in the Windows console
    return True


set_colour(_auto_colour())


# ══════════════════════════════════════════════════════════
# PRINTING
# ══════════════════════════════════════════════════════════
def banner(title, sub=""):
    print(f"\n{CYN}{'═' * 54}{R}\n{B}{WHT}  {title}{R}")
    if sub:
        print(f"  {DIM}{sub}{R}")
    print(f"{CYN}{'═' * 54}{R}")


def section(title):
    print(f"\n  {BLU}{'═' * 50}{R}\n  {B}{WHT}  {title}{R}\n  {BLU}{'═' * 50}{R}\n")


def ok(msg):
    print(f"  {GRN}✓ {msg}{R}")


def warn(msg):
    print(f"  {YLW}⚠ {msg}{R}")


def err(msg):
    print(f"  {RED}✗ {msg}{R}")


def info(msg):
    print(f"  {msg}")


def dim(msg):
    print(f"  {DIM}{msg}{R}")


def show_cmd(cmd):
    """Print the exact command being run (so you slowly learn the raw adb commands)."""
    print(f"  {DIM}$ {' '.join(shlex.quote(str(c)) for c in cmd)}{R}")


def clear():
    os.system("cls" if os.name == "nt" else "clear")


def pause(msg="Press Enter to continue..."):
    input(f"\n  {DIM}{msg}{R}")


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def stamp():
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def trunc(text, width):
    text = str(text)
    return text if len(text) <= width else text[:width - 1] + "…"


def human_size(n):
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def age_text(ts_string):
    """'2026-11-18 11:55:00' -> '3h ago'. Empty string if unknown."""
    try:
        then = datetime.strptime(ts_string, "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return ""
    secs = int((datetime.now() - then).total_seconds())
    if secs < 90:
        return "just now"
    if secs < 5400:
        return f"{secs // 60}m ago"
    if secs < 172800:
        return f"{secs // 3600}h ago"
    return f"{secs // 86400}d ago"


# ══════════════════════════════════════════════════════════
# PROMPTS
# ══════════════════════════════════════════════════════════
def ask(prompt, default=None):
    suffix = f" {DIM}[{default}]{R}" if default not in (None, "") else ""
    val = input(f"  {CYN}{prompt}{suffix}:{R} ").strip()
    return val or default


def ask_choice(prompt, options, default):
    """Keep asking until the answer is one of `options` (typos re-ask, never guess)."""
    while True:
        val = (ask(prompt, default) or default).lower()
        if val in options:
            return val
        warn(f"'{val}' is not valid. Choose one of: {', '.join(options)}")


def yes(text):
    return (text or "").strip().lower() in ("y", "yes")


def confirm(prompt, default=False):
    hint = "Y/n" if default else "y/N"
    val = ask(f"{prompt} ({hint})")
    if val is None:
        return default
    return yes(val)


def confirm_typed(prompt, word="YES"):
    return input(f"  {RED}{prompt} (type {word} to confirm):{R} ").strip() == word


def choose(title, options, default=1):
    """Numbered single choice. Returns a 0-based index, or None if cancelled."""
    print(f"\n  {B}{title}{R}")
    for i, opt in enumerate(options, 1):
        print(f"   {CYN}{i:>2}{R}  {opt}")
    print(f"   {CYN} 0{R}  Cancel")
    val = ask("Pick", str(default) if default else None)
    if val and val.isdigit() and 1 <= int(val) <= len(options):
        return int(val) - 1
    if val and val != "0":
        warn("Invalid choice.")
    return None


# ══════════════════════════════════════════════════════════
# JSON FILES
# ══════════════════════════════════════════════════════════
def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, obj, private=False):
    """Write atomically (temp file then rename) so a crash can't leave half a file."""
    path = os.path.abspath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)
    if private:
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
    os.replace(tmp, path)


# ══════════════════════════════════════════════════════════
# SYSTEM
# ══════════════════════════════════════════════════════════
def is_termux():
    return "com.termux" in os.environ.get("PREFIX", "")


def lan_ips():
    """Every private IPv4 address of this computer (works with no internet).
    Borrowed from ToolTrack's netutil.py."""
    found = []

    def add(ip):
        if (ip and ip not in found and not ip.startswith(("127.", "169.254.", "0."))
                and ip.count(".") == 3):
            found.append(ip)

    for probe in ("192.0.2.1", "10.255.255.255", "192.168.255.255"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect((probe, 80))
                add(s.getsockname()[0])
        except OSError:
            pass
    try:
        for entry in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            add(entry[4][0])
    except OSError:
        pass
    return found
