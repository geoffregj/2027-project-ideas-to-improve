#!/usr/bin/env python3
"""check_skills.py - check every skill loads. Usage: check_skills.py [SKILLS_FOLDER]
Catches: bad YAML header (like a ': ' inside the description), empty instructions,
name that does not match the folder."""
import os, re, sys

try:
    import yaml
except ImportError:
    yaml = None


def folder():
    if len(sys.argv) > 1:
        return os.path.expanduser(sys.argv[1])
    f = os.path.expanduser("~/ollama-tools/skills_dir.txt")
    return open(f).read().strip() if os.path.exists(f) else os.path.expanduser("~/.ollama/skills")


bad = 0
base = folder()
for name in sorted(os.listdir(base)):
    f = os.path.join(base, name, "SKILL.md")
    if not os.path.isfile(f):
        continue
    parts = open(f, encoding="utf-8").read().split("---", 2)
    problems = []
    if len(parts) < 3:
        problems.append("missing --- header")
    else:
        head, body = parts[1], parts[2]
        try:
            meta = yaml.safe_load(head) if yaml else None
        except Exception as e:
            meta = None
            problems.append("YAML error: " + str(e).splitlines()[0])
        if meta is None and not yaml:
            d = re.search(r"(?m)^description:\s*(.*)$", head)
            if d and ": " in d.group(1) and not d.group(1).lstrip().startswith(('"', "'")):
                problems.append("description has ': ' - wrap it in double quotes")
        if isinstance(meta, dict):
            if meta.get("name") != name:
                problems.append(f"name '{meta.get('name')}' does not match folder '{name}'")
            if not meta.get("description"):
                problems.append("no description")
        if len(body.split()) < 10:
            problems.append("instructions are empty or too short")
    print(("PROBLEM  " if problems else "ok       ") + name + ("  -> " + "; ".join(problems) if problems else ""))
    bad += bool(problems)
print("\nAll skills look fine." if not bad else f"\n{bad} skill(s) need fixing.")
