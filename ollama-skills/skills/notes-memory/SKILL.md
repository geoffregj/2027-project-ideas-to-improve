---
name: notes-memory
description: Remember and recall things between chats. Use when the user says remember, note this, what did I tell you, or wants to import saved facts.
---
# Notes

Notes live in `~/ollama-notes.md`.

- Save: `python3 ~/ollama-tools/notes.py add "TEXT"`
- Recent: `python3 ~/ollama-tools/notes.py show 15`
- Search: `python3 ~/ollama-tools/notes.py search WORD`
- Import a text file (one fact per line): `python3 ~/ollama-tools/notes.py import FILE.txt`

Rules
- Save short facts, one per note. Never save passwords or private keys.
- Before saying you don't know something about the user, search the notes.
- Notes are not deleted by this skill. Tell the user to edit the file for removals.
