# Photogram

LAN media library and feed. Flask + SQLite + Waitress.

## Run
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python server2.py
```
Optional: `ffmpeg` for video thumbnails.

The first account created is the admin. Pick a long invite code, or leave it blank to generate one.
The server listens on your whole network over plain HTTP, so do not expose it to the internet without HTTPS.

Folder layout and feed features: [README.txt](README.txt).
