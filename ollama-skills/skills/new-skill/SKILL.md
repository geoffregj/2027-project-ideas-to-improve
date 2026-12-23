---
name: new-skill
description: Create a new skill for this assistant. Use when the user wants to teach you a reusable task or asks to make or fix a skill.
---
# Make a skill

1. Pick a short lowercase name with hyphens, one job only.
2. Create the folder: `python3 ~/ollama-tools/new_skill.py NAME "What it does. Use when ..."`
3. Open the new `SKILL.md` and replace the TODO lines with 3-6 numbered steps.
4. Test it by asking for the task in a fresh chat.

Good skills for small models
- Under 200 words. Exact commands, not advice.
- Put hard work in a small script and call it, instead of explaining how.
- The description says what it does AND when to use it.
- Say what NOT to do (never overwrite originals, never guess).
