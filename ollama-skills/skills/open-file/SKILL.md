---
name: open-file
description: Safely look inside any file or folder (text, JSON, CSV, PDF, DOCX), including big ones. Use before reading, summarizing or answering questions about a file.
---
# Open a file safely

Your memory is small. NEVER `cat` a big file. You CAN read the user's files with bash.

1. Folder: `python3 ~/ollama-tools/peek.py FOLDER` (newest file first, with dates)
2. Newest file of a kind: `python3 ~/ollama-tools/peek.py FOLDER --newest json`
3. A file: `python3 ~/ollama-tools/peek.py FILE`
4. Big JSON shows its keys and sizes. Open one part: `peek.py FILE --path system.cpu`
5. More text: add `--lines 100`.
6. Image with text: `tesseract IMAGE stdout`
7. Office files: `python3 ~/ollama-tools/lo_convert.py FILE csv`, then peek the result.

Rules
- Use full paths starting with /home/YOUR_USER/ (the Read tool does not understand `~`). Example: /home/YOUR_USER/pc_inventory
- Never guess which file is newest from its name. Use peek.py.
- Ignore terminal text pasted into the chat. Check the real files with commands.
- Summarize only what you saw. Say which parts you did not read.
