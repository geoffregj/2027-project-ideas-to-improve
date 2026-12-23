#!/usr/bin/env python3
"""make_pptx.py - outline (Markdown) -> PowerPoint.  Needs: pip install python-pptx
Usage: ~/python/bin/python make_pptx.py OUTLINE.md OUT.pptx
Outline format:
  # Deck title
  Optional subtitle line
  ## Slide title
  - bullet
    - sub bullet (indent 2 spaces)
  Notes: speaker notes for that slide"""
import os, sys

try:
    from pptx import Presentation
except ImportError:
    sys.exit("error: python-pptx missing. Run:  ~/python/bin/pip install python-pptx")


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    src, dst = (os.path.expanduser(x) for x in sys.argv[1:])
    prs = Presentation()
    slide = None
    title_done = False
    body = None
    for raw in open(src, encoding="utf-8", errors="replace").read().splitlines():
        s = raw.strip()
        if not s:
            continue
        if s.startswith("# ") and not title_done:
            slide = prs.slides.add_slide(prs.slide_layouts[0])
            slide.shapes.title.text = s[2:].strip()
            body = slide.placeholders[1].text_frame
            body.text = ""
            title_done = True
            first = True
        elif s.startswith("## "):
            slide = prs.slides.add_slide(prs.slide_layouts[1])
            slide.shapes.title.text = s[3:].strip()
            body = slide.placeholders[1].text_frame
            first = True
        elif s.lower().startswith("notes:") and slide is not None:
            slide.notes_slide.notes_text_frame.text = s[6:].strip()
        elif slide is not None:
            level = 1 if raw.startswith(("  ", "\t")) and s[:1] in "-*" else 0
            text = s.lstrip("-* ").strip()
            p = body.paragraphs[0] if first else body.add_paragraph()
            first = False
            p.text = text
            p.level = level
    prs.save(dst)
    print(f"Created: {dst} ({len(prs.slides)} slides)")


if __name__ == "__main__":
    main()
