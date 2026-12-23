---
name: morning-brief
description: "Daily status brief of this laptop (time, battery, disk, updates, models, notes). Use ONLY when the user asks for the morning brief or daily status."
---
# Morning brief

1. Run: `python3 ~/ollama-tools/morning.py`
2. Reply with one line each, in this order, using the printed numbers: Uptime, Memory, Disk, Battery, Updates, Models.
3. Then add "Needs attention:" only if disk is under 20 GB free, battery is under 30%, or updates are over 50. Otherwise write "Nothing urgent."
4. Repeat any recent notes.

Rules
- Do not add opinions like "healthy" or "running smoothly". Numbers only.
- Do not invent weather, news or calendar items. This tool is offline.
