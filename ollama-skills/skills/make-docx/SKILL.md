---
name: make-docx
description: Create a Word document (.docx), PDF or ODT from text. Use when the user wants a letter, report, CV, notes or any document file.
---
# Make a document

1. Write the content as Markdown into a file, for example `~/Documents/report.md`.
   Allowed: # headings, paragraphs, - bullets, 1. numbers, **bold**, *italic*, | tables |.
   Not allowed: nested lists, images.
2. Convert: `python3 ~/ollama-tools/md2doc.py ~/Documents/report.md ~/Documents/report.docx`
   Use `.pdf` instead of `.docx` for a PDF.
3. Tell the user the "Created:" path.

Editing a Word file
- Read it: `python3 ~/ollama-tools/peek.py FILE.docx`
- Rewrite as Markdown with the changes and create a NEW file. The original styling will not carry over. Tell the user.

Rules
- Keep the user's wording unless asked to change it.
- Never overwrite the original.
