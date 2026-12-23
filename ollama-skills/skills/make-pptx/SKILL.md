---
name: make-pptx
description: Create a PowerPoint (.pptx) slide deck from an outline. Use when the user asks for slides, a presentation or a deck.
---
# Make slides

1. Write an outline file, for example `~/Documents/deck.md`:
```
# Deck title
Subtitle line
## Slide title
- point one
  - sub point
Notes: what to say
```
2. Build: `~/python/bin/python ~/ollama-tools/make_pptx.py ~/Documents/deck.md ~/Documents/deck.pptx`
3. If it says python-pptx is missing: `~/python/bin/pip install python-pptx`, then retry.

Rules
- At most 7 slides unless asked. At most 5 bullets per slide, under 12 words each.
- One idea per slide. No long paragraphs.
- Report the "Created:" path.
