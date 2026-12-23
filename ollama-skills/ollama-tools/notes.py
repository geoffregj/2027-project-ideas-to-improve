#!/usr/bin/env python3
"""notes.py - a simple memory file shared across chats (~/ollama-notes.md).
  add "text"        remember something
  show [N]          last N notes (default 15)
  search WORD       find notes containing WORD
  import FILE       add every non-empty line of a text file as a note"""
import os, sys
from datetime import datetime

F = os.path.expanduser("~/ollama-notes.md")


def lines():
    return open(F, encoding="utf-8").read().splitlines() if os.path.exists(F) else []


def add(text):
    with open(F, "a", encoding="utf-8") as f:
        f.write(f"- {datetime.now():%Y-%m-%d %H:%M} | {text.strip()}\n")


def main():
    a = sys.argv[1:]
    if not a:
        sys.exit(__doc__)
    if a[0] == "add" and len(a) > 1:
        add(" ".join(a[1:])); print("Saved.")
    elif a[0] == "show":
        n = int(a[1]) if len(a) > 1 and a[1].isdigit() else 15
        print("\n".join(lines()[-n:]) or "(no notes yet)")
    elif a[0] == "search" and len(a) > 1:
        w = " ".join(a[1:]).lower()
        hits = [l for l in lines() if w in l.lower()]
        print("\n".join(hits[-30:]) or "(nothing found)")
    elif a[0] == "import" and len(a) > 1:
        n = 0
        for l in open(os.path.expanduser(a[1]), encoding="utf-8", errors="replace"):
            if l.strip():
                add(l.strip()[:500]); n += 1
        print(f"Imported {n} notes.")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
