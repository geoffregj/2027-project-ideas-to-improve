#!/usr/bin/env python3
"""new_skill.py - create a new skill folder with a template SKILL.md.
Usage: new_skill.py NAME "One sentence: what it does. Use when ..." """
import json, os, re, sys


def skills_dir():
    if os.environ.get("SKILLS_DIR"):
        return os.path.expanduser(os.environ["SKILLS_DIR"])
    f = os.path.expanduser("~/ollama-tools/skills_dir.txt")
    if os.path.exists(f):
        return open(f).read().strip()
    sys.exit("error: skills folder unknown. Run install.sh again or set SKILLS_DIR.")


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    name, desc = sys.argv[1], sys.argv[2].replace("\n", " ").strip()
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name):
        sys.exit("error: name must be lowercase letters, digits and hyphens, e.g. my-skill")
    d = os.path.join(skills_dir(), name)
    if os.path.exists(d):
        sys.exit(f"error: skill already exists: {d}")
    os.makedirs(d)
    body = f"""---
name: {name}
description: {json.dumps(desc, ensure_ascii=False)}
---
# {name}

TODO: write 3-6 numbered steps. Each step = one exact command or one clear action.

1. ...
2. ...

Rules
- ...
"""
    open(os.path.join(d, "SKILL.md"), "w", encoding="utf-8").write(body)
    print("Created:", os.path.join(d, "SKILL.md"), "\nNow edit it and replace the TODO lines.")


if __name__ == "__main__":
    main()
