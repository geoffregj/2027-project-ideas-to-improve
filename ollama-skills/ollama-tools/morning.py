#!/usr/bin/env python3
"""morning.py - offline status brief for this laptop. No network needed."""
import glob, os, shutil, subprocess
from datetime import datetime


def sh(cmd, t=15):
    try:
        return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=t).stdout.strip()
    except Exception:
        return ""


print(f"MORNING BRIEF  {datetime.now():%A %d %B %Y, %H:%M}")
print("Uptime:", sh("uptime -p") or "?")
mem = sh("free -h | awk '/Mem:/ {print $3\" used of \"$2}'")
print("Memory:", mem or "?")
du = shutil.disk_usage("/")
print(f"Disk /: {du.free/1e9:.0f} GB free of {du.total/1e9:.0f} GB")
bat = glob.glob("/sys/class/power_supply/BAT*/capacity")
if bat:
    st = open(os.path.join(os.path.dirname(bat[0]), "status")).read().strip()
    print(f"Battery: {open(bat[0]).read().strip()}% ({st})")
temp = sh("sensors 2>/dev/null | grep -m1 -E 'Tctl|Package|temp1'")
if temp:
    print("CPU temp:", temp)
up = sh("apt list --upgradable 2>/dev/null | grep -c upgradable", 30)
print("Updates waiting:", up or "?")
models = sh("ollama list 2>/dev/null | tail -n +2 | awk '{print $1}'")
print("Ollama models installed:", ", ".join(models.split()) if models else "none / Ollama not running")
nf = os.path.expanduser("~/ollama-notes.md")
if os.path.exists(nf):
    last = open(nf, encoding="utf-8").read().splitlines()[-5:]
    print("Recent notes:\n  " + "\n  ".join(last))
