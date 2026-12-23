# Local chat

Browser chat UI for Ollama with voice, OCR, export and optional code tools.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python3 server.py                     # this computer only: http://127.0.0.1:8000
CHAT_HOST=0.0.0.0 python3 server.py   # your network: open the printed link with its token
```
Needs Ollama running. Set `CHAT_TOKEN` to keep the same password between runs.
Optional: `pip install python-docx kokoro piper-tts`, and `tesseract-ocr` for OCR.

**Code tools run programs on your computer with your user's permissions.** The workspace folder is not a sandbox. Read every request before approving it, and keep `CODE_APPROVE=ask`.

The link is plain HTTP, so use it only on a network you trust.
