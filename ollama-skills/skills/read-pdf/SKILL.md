---
name: read-pdf
description: Read text from a PDF, including scanned PDFs. Use when the user wants to read, summarize or quote a PDF.
---
# Read a PDF

1. Info: `python3 ~/ollama-tools/pdf_tools.py info FILE.pdf`
2. Text, pages 1-5: `python3 ~/ollama-tools/pdf_tools.py text FILE.pdf 1 5`
3. If it says SCANNED, use OCR on a few pages: `python3 ~/ollama-tools/pdf_tools.py ocr FILE.pdf 1 3`

Rules
- Read 5 pages at a time at most. Long PDFs: read the pages the user needs.
- OCR is slow and can contain mistakes. Warn the user about names and numbers.
- Copy names and numbers exactly. Do not guess missing text.
