# Music / video downloader

Menu wrapper around yt-dlp for Termux.

```bash
pkg install python ffmpeg nodejs
pip install -U yt-dlp
termux-setup-storage
python musicdownloader.py
```
It uses `~/cookies.txt` if present. That file is a login: never commit or share it.
Only download content you have the right to download.
