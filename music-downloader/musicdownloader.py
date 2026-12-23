#!/usr/bin/env python3
"""
YTDL v1.2 — Termux Edition (yt-dlp wrapper)

Changes from v1.1:
  - Quality/type input is validated (typos like "480o" re-ask instead of
    silently becoming "best").
  - Strict video format: never silently falls back to a low-res combined
    stream (e.g. the 360p format 18). If no client can deliver the quality,
    you are asked before accepting a lower one.
  - Height is part of the filename, so a 1080p run can't be skipped with
    "already been downloaded" because an old 360p file has the same name.
  - Prefers H.264 + AAC (plays everywhere) over AV1 + Opus.
  - --no-playlist, concurrent fragments, ~ expansion, URL normalising.
  - Uses ~/cookies.txt automatically if it exists.
  - Saves to shared storage (~/storage/...) when termux-setup-storage was
    run, so files show up in the Android gallery / file manager.

Requires: pkg install python ffmpeg nodejs
          pip install -U yt-dlp
"""

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime

os.system("clear")

# ══════════════════════════════════════════════════════════
# PATHS & COLOURS
# ══════════════════════════════════════════════════════════
HOME = os.path.expanduser("~")


def pick_dir(shared_name, fallback_name):
    """Use Android shared storage if termux-setup-storage was run."""
    shared = os.path.join(HOME, "storage", shared_name)
    return shared if os.path.isdir(shared) else os.path.join(HOME, fallback_name)


MUSIC_DIR = pick_dir("music", "Music")
MOVIES_DIR = pick_dir("movies", "Movies")
COOKIES_FILE = os.path.join(HOME, "cookies.txt")

R = "\033[0m"; B = "\033[1m"; DIM = "\033[2m"
CYN = "\033[96m"; YLW = "\033[93m"; GRN = "\033[92m"
RED = "\033[91m"; WHT = "\033[97m"; BLU = "\033[94m"

AUDIO_QUALITIES = {"best": "0", "good": "5", "low": "9"}
VIDEO_HEIGHTS = {"best": None, "1080p": 1080, "720p": 720, "480p": 480, "360p": 360}

SEARCH_RESULTS = 8

# Clients tried in order (None = yt-dlp default)
PLAYER_CLIENTS = [None, "tv", "web_safari", "ios", "android"]


# ══════════════════════════════════════════════════════════
# HELPERS
# ══════════════════════════════════════════════════════════
def section(title):
    print(f"\n  {BLU}{'═'*50}{R}\n  {B}{WHT}  {title}{R}\n  {BLU}{'═'*50}{R}\n")


def log(msg, colour=DIM):
    print(f"  {colour}[{datetime.now().strftime('%H:%M:%S')}] {msg}{R}")


def ask(prompt, default=None):
    suffix = f" {DIM}[{default}]{R}" if default else ""
    val = input(f"  {CYN}{prompt}{suffix}:{R} ").strip()
    return val or default


def ask_choice(prompt, options, default):
    """Keep asking until the answer is one of `options`."""
    while True:
        val = (ask(prompt, default) or default).lower()
        if val in options:
            return val
        print(f"  {YLW}'{val}' is not valid. Choose one of: {', '.join(options)}{R}")


def yes(text):
    return (text or "").lower() in ("y", "yes")


def ensure_yt_dlp():
    if not shutil.which("yt-dlp"):
        print(f"\n  {RED}✗ yt-dlp not found on PATH.{R}")
        print(f"  {DIM}Install it with:{R} pip install -U yt-dlp\n")
        sys.exit(1)
    if not shutil.which("ffmpeg"):
        print(f"\n  {YLW}⚠ ffmpeg not found — audio conversion / video merging will fail.{R}")
        print(f"  {DIM}Install it with:{R} pkg install ffmpeg\n")
    if not (shutil.which("node") or shutil.which("deno")):
        print(f"\n  {YLW}⚠ no JS runtime (node/deno) — YouTube challenge solving may fail.{R}")
        print(f"  {DIM}Install it with:{R} pkg install nodejs\n")


URL_PREFIXES = ("http://", "https://", "www.", "youtu.be/",
                "youtube.com/", "m.youtube.com/", "music.youtube.com/")


def is_url(text):
    return text.lower().startswith(URL_PREFIXES)


def normalize_url(text):
    return text if text.lower().startswith(("http://", "https://")) else "https://" + text


def fmt_duration(seconds):
    if not seconds:
        return "--:--"
    seconds = int(seconds)
    m, s = divmod(seconds, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


# ══════════════════════════════════════════════════════════
# SEARCH
# ══════════════════════════════════════════════════════════
def search_youtube(query, max_results=SEARCH_RESULTS):
    cmd = [
        "yt-dlp", f"ytsearch{max_results}:{query}",
        "--flat-playlist", "--dump-json", "--no-warnings",
    ]
    log(f"Searching for: {query}")
    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.returncode != 0:
        print(f"  {RED}✗ Search failed.{R}")
        if result.stderr.strip():
            print(f"  {DIM}{result.stderr.strip().splitlines()[-1]}{R}")
        return []

    hits = []
    for line in result.stdout.strip().splitlines():
        if not line.strip():
            continue
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not data.get("id"):
            continue
        hits.append({
            "title": data.get("title") or "Untitled",
            "id": data["id"],
            "duration": data.get("duration"),
            "uploader": data.get("uploader") or data.get("channel") or "Unknown",
        })
    return hits


def choose_from_search(query):
    hits = search_youtube(query)
    if not hits:
        print(f"  {YLW}No results found.{R}")
        return None

    print()
    for i, h in enumerate(hits, 1):
        print(f"  {B}{CYN}{i:>2}{R}  {WHT}{h['title']}{R}")
        print(f"      {DIM}{h['uploader']} · {fmt_duration(h['duration'])}{R}")
    print()

    choice = ask(f"Pick a number (1-{len(hits)}, or blank to cancel)")
    if not choice:
        return None
    if not choice.isdigit() or not (1 <= int(choice) <= len(hits)):
        print(f"  {YLW}Invalid choice.{R}")
        return None

    picked = hits[int(choice) - 1]
    print(f"  {GRN}✓ Selected: {picked['title']}{R}")
    return f"https://www.youtube.com/watch?v={picked['id']}"


# ══════════════════════════════════════════════════════════
# DOWNLOAD
# ══════════════════════════════════════════════════════════
def build_command(url, media_type, quality, out_dir, cookies_file,
                  player_client=None, strict=True):
    # Height in the filename: different qualities never collide.
    name = "%(title)s.%(ext)s" if media_type == "audio" else "%(title)s_%(height)sp.%(ext)s"

    cmd = ["yt-dlp", "--js-runtimes", "node", url,
           "-o", f"{out_dir}/{name}", "--restrict-filenames",
           "--no-playlist", "-N", "4"]

    if player_client:
        cmd += ["--extractor-args", f"youtube:player_client={player_client}"]

    if cookies_file:
        cmd += ["--cookies", cookies_file]

    if media_type == "audio":
        q = AUDIO_QUALITIES[quality]
        cmd += ["-f", "bestaudio/best", "-x", "--audio-format", "mp3",
                "--audio-quality", q]
    else:
        cap = VIDEO_HEIGHTS[quality]
        if cap:
            video_f = f"bv[height<={cap}]+ba"
            loose_f = video_f + f"/b[height<={cap}]"
            sort = f"res:{cap},vcodec:h264,acodec:m4a"
        else:
            video_f = "bv+ba"
            loose_f = "bv+ba/b"
            sort = "res,vcodec:h264,acodec:m4a"
        # strict = separate video-only + audio-only streams only.
        # That excludes the 360p combined format 18, so it can't sneak in.
        cmd += ["-f", video_f if strict else loose_f,
                "-S", sort, "--merge-output-format", "mp4"]

    return cmd


def run_attempts(url, media_type, quality, out_dir, cookies_file, strict):
    """Try each client. Returns the client label that worked, or None."""
    for i, client in enumerate(PLAYER_CLIENTS, 1):
        label = client or "default"
        log(f"Attempt {i}/{len(PLAYER_CLIENTS)} (client: {label})")
        cmd = build_command(url, media_type, quality, out_dir,
                            cookies_file, client, strict)
        if subprocess.run(cmd).returncode == 0:
            return label
        print(f"  {YLW}Client '{label}' failed — trying next...{R}\n")
    return None


def download(url, media_type, quality, out_dir, cookies_file):
    try:
        os.makedirs(out_dir, exist_ok=True)
    except OSError as e:
        print(f"  {RED}✗ Can't use folder {out_dir}: {e}{R}\n")
        return

    label = run_attempts(url, media_type, quality, out_dir, cookies_file, strict=True)
    lowered = False

    if label is None and media_type == "video":
        print(f"  {YLW}No client could deliver separate video+audio streams for "
              f"'{quality}'.{R}")
        print(f"  {DIM}A combined fallback exists on most videos but is often only 360p.{R}")
        if yes(ask("Accept a lower-quality fallback? (y/n)", "n")):
            label = run_attempts(url, media_type, quality, out_dir,
                                 cookies_file, strict=False)
            lowered = label is not None

    if label:
        print(f"\n  {GRN}✓ Done — saved to {out_dir} (client: {label}){R}")
        if lowered:
            print(f"  {YLW}⚠ Fallback used — check the _NNNp in the filename for the "
                  f"real height.{R}")
        print()
        return

    print(f"\n  {RED}✗ All clients failed.{R}")
    print(f"  {DIM}If you saw 'HTTP Error 429' or 'Sign in to confirm you're not a "
          f"bot', your IP is rate-limited: switch VPN server / toggle airplane mode, "
          f"or put a cookies.txt at {COOKIES_FILE}.{R}\n")


# ══════════════════════════════════════════════════════════
# MAIN
# ══════════════════════════════════════════════════════════
def main():
    print(f"\n{CYN}{'═'*54}{R}")
    print(f"{B}{WHT}  YTDL v1.2 — Termux Audio / Video Downloader{R}")
    print(f"{CYN}{'═'*54}{R}")
    print(f"  {DIM}Music  → {MUSIC_DIR}{R}")
    print(f"  {DIM}Movies → {MOVIES_DIR}{R}")
    cookies = COOKIES_FILE if os.path.isfile(COOKIES_FILE) else ""
    if cookies:
        print(f"  {DIM}Cookies → {cookies}{R}")
    print(f"{CYN}{'═'*54}{R}")

    ensure_yt_dlp()

    while True:
        section("New Download")

        raw = ask("URL or search term")
        if not raw:
            print(f"  {YLW}Nothing entered — try again.{R}")
            continue

        if is_url(raw):
            url = normalize_url(raw)
        else:
            url = choose_from_search(raw)
            if not url:
                continue

        media_type = ask_choice("Type (audio/video)", ("audio", "video"), "audio")

        if media_type == "audio":
            qualities, default_out = AUDIO_QUALITIES, MUSIC_DIR
        else:
            qualities, default_out = VIDEO_HEIGHTS, MOVIES_DIR
        print(f"  {DIM}Qualities: {', '.join(qualities)}{R}")

        quality = ask_choice("Quality", tuple(qualities), "best")
        out_dir = os.path.expanduser(ask("Save to folder", default_out))

        download(url, media_type, quality, out_dir, cookies)

        if not yes(ask("Download another? (y/n)", "y")):
            break

    print(f"\n  {DIM}Session ended.{R}\n")


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        print(f"\n\n  {GRN}Catch you later!{R}\n")
