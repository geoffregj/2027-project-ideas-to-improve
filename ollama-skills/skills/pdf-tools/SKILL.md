---
name: pdf-tools
description: Merge, split or convert PDF files and turn pages into images. Use for joining PDFs, extracting pages, or making a PDF from a document.
---
# PDF jobs

- Merge: `python3 ~/ollama-tools/pdf_tools.py merge OUT.pdf A.pdf B.pdf`
- Pages 3 to 5 only: `python3 ~/ollama-tools/pdf_tools.py split IN.pdf 3 5 OUT.pdf`
- Page to image: `python3 ~/ollama-tools/pdf_tools.py topng IN.pdf PREFIX 1`
- Make a PDF from writing: use the make-docx skill and end the name with .pdf
- Word to PDF: `python3 ~/ollama-tools/lo_convert.py FILE.docx pdf`

Rules
- Never overwrite the user's original file. Write to a new name.
- You cannot fill forms or rotate pages. Say so.
- Report the "Created:" path when done.
