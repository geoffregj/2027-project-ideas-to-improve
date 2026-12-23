# ClipForge — local video & image editor (Termux + Linux Mint)

    unzip clipforge.zip && cd clipforge
    python3 clipforge.py            # colourful menu
    python3 clipforge.py serve      # web editor at http://127.0.0.1:8765
    python3 clipforge.py serve --lan   # also reachable from your phone/PC (token-protected link is printed)

Needs `python3`, `ffmpeg` (+ffprobe). Optional: `yt-dlp` + `nodejs` (Web tab), Pillow (image thumbnails), a DejaVu font (text clips).
Termux: `pkg install python ffmpeg nodejs python-pillow ttf-dejavu && pip install -U yt-dlp`
Mint:   `sudo apt install ffmpeg nodejs fonts-dejavu-core python3-pil && pip install --user yt-dlp`  (or pipx)

Library/projects: ~/ClipForge   Exports: ~/storage/movies/ClipForge (Termux, after termux-setup-storage) or ~/ClipForge/exports

Editor: Media / Text / Filters / Web tabs · timeline (drag, trim, snap, split, fades, speed) · drag text & images in the preview ·
Export MP4, WebM, GIF, MP3 or a PNG of the current frame. Big or odd files get a 720p proxy so preview never hangs; export always uses the original.
Shortcuts: Space play, S split, Del delete (Shift = close gap), arrows step, Ctrl+Z/Y undo/redo, Ctrl+D duplicate, +/- zoom.
