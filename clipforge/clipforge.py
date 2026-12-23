#!/usr/bin/env python3
"""
ClipForge v1.0 - local video / image editor (Termux + Linux Mint)

  python3 clipforge.py                 colourful menu
  python3 clipforge.py serve           start the web editor  (--lan to open it to your network)
  python3 clipforge.py import URL      download into the library (yt-dlp)
  python3 clipforge.py render NAME     render a saved project from the terminal
  python3 clipforge.py doctor          check what is installed

Needs: python3, ffmpeg + ffprobe.   Optional: yt-dlp (+ node or deno), Pillow (nicer image thumbnails).
Everything is stdlib otherwise. Folder layout:  clipforge.py + web/ (index.html, app.css, app.js)
Your stuff lives in ~/ClipForge  (media, projects, cache). Exports go to ~/storage/movies/ClipForge
on Termux (if termux-setup-storage was run), else ~/ClipForge/exports.
"""
import argparse, json, mimetypes, os, re, secrets, shutil, socket, subprocess, sys, threading, time, uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, unquote

try:
    from PIL import Image, ImageOps
except Exception:                      # Pillow is optional
    Image = None

VERSION = "1.0"
HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(HERE, "web")
HOME = os.path.expanduser("~")
PREFIX = os.environ.get("PREFIX", "/data/data/com.termux/files/usr")
IS_TERMUX = os.path.isdir("/data/data/com.termux") or "com.termux" in os.environ.get("PREFIX", "")

R = "\033[0m"; B = "\033[1m"; DIM = "\033[2m"
CYN = "\033[96m"; YLW = "\033[93m"; GRN = "\033[92m"
RED = "\033[91m"; WHT = "\033[97m"; BLU = "\033[94m"; MAG = "\033[95m"

VIDEO_EXT = {".mp4", ".mkv", ".mov", ".webm", ".avi", ".flv", ".m4v", ".3gp", ".ts", ".gif", ".wmv"}
AUDIO_EXT = {".mp3", ".m4a", ".wav", ".flac", ".ogg", ".opus", ".aac", ".wma"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".heic", ".avif", ".tif", ".tiff"}
ALL_EXT = VIDEO_EXT | AUDIO_EXT | IMAGE_EXT
BROWSER_IMG = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
BROWSER_AUD = {".mp3", ".m4a", ".aac", ".wav", ".ogg", ".opus", ".flac"}
BROWSER_VID = {".mp4", ".m4v", ".webm", ".mov"}

DATA = MEDIA_DIR = CACHE_DIR = PROJ_DIR = TMP_DIR = EXPORT_DIR = ""
TOKEN = ""
LOCK = threading.RLock()
MEDIA = {}                      # id -> entry
JOBS = {}                       # id -> job dict
PROCS = {}                      # job id -> Popen
FF_SLOT = threading.Semaphore(1 if IS_TERMUX else 2)   # heavy ffmpeg jobs at once


# ══════════════════════════════════════════════════════════
# SETUP / SMALL HELPERS
# ══════════════════════════════════════════════════════════
def init_dirs(data=None):
    global DATA, MEDIA_DIR, CACHE_DIR, PROJ_DIR, TMP_DIR, EXPORT_DIR
    DATA = os.path.expanduser(data or os.environ.get("CLIPFORGE_DATA") or os.path.join(HOME, "ClipForge"))
    MEDIA_DIR, CACHE_DIR = os.path.join(DATA, "media"), os.path.join(DATA, "cache")
    PROJ_DIR, TMP_DIR = os.path.join(DATA, "projects"), os.path.join(DATA, "tmp")
    shared = os.path.join(HOME, "storage", "movies")
    EXPORT_DIR = os.path.join(shared, "ClipForge") if os.path.isdir(shared) else os.path.join(DATA, "exports")
    for d in (MEDIA_DIR, CACHE_DIR, PROJ_DIR, TMP_DIR, EXPORT_DIR):
        os.makedirs(d, exist_ok=True)
    load_media()


def load_media():
    MEDIA.clear()
    try:
        with open(os.path.join(DATA, "media.json")) as f:
            for m in json.load(f):
                if os.path.isfile(m.get("path", "")):
                    MEDIA[m["id"]] = m
    except (OSError, ValueError):
        pass


def save_media():
    with LOCK:
        tmp = os.path.join(DATA, "media.json.tmp")
        with open(tmp, "w") as f:
            json.dump(list(MEDIA.values()), f)
        os.replace(tmp, os.path.join(DATA, "media.json"))


def num(v, default, lo, hi):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    if v != v:
        return default
    return max(lo, min(hi, v))


def even(n):
    return max(2, int(n) // 2 * 2)


def color(v, default="#ffffff"):
    return v if isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", v) else default


def safe_name(s, fallback="file"):
    s = re.sub(r"[^\w.\- ]", "_", s or "").strip(" ._")[:80]
    return s or fallback


def local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


def find_font(weight):
    bold = weight == "bold"
    names = ["DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"]
    dirs = ["/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/TTF", f"{PREFIX}/share/fonts/TTF",
            "/usr/share/fonts/dejavu", "/usr/share/fonts/truetype/liberation", "/system/fonts"]
    extra = ["LiberationSans-Bold.ttf" if bold else "LiberationSans-Regular.ttf",
             "Roboto-Bold.ttf" if bold else "Roboto-Regular.ttf", "DroidSans-Bold.ttf" if bold else "DroidSans.ttf"]
    for d in dirs:
        for n in names + extra:
            p = os.path.join(d, n)
            if os.path.isfile(p):
                return p
    return None


def tool_report():
    return {"ffmpeg": bool(shutil.which("ffmpeg")), "ffprobe": bool(shutil.which("ffprobe")),
            "yt_dlp": bool(shutil.which("yt-dlp")), "js_runtime": bool(shutil.which("node") or shutil.which("deno")),
            "pillow": Image is not None, "font": bool(find_font("bold"))}


# ══════════════════════════════════════════════════════════
# MEDIA: probe, thumbnails, proxies
# ══════════════════════════════════════════════════════════
def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return None
    try:
        info = json.loads(r.stdout)
    except ValueError:
        return None
    streams = info.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"
              and not s.get("disposition", {}).get("attached_pic")), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fmt = info.get("format", {})
    out = {"duration": num(fmt.get("duration"), 0, 0, 1e6), "width": 0, "height": 0, "fps": 0,
           "has_audio": a is not None, "vcodec": "", "pix_fmt": "", "bit_rate": num(fmt.get("bit_rate"), 0, 0, 1e12)}
    if v:
        w, h = int(v.get("width") or 0), int(v.get("height") or 0)
        rot = 0
        try:
            rot = int(float(v.get("tags", {}).get("rotate", 0)))
            for sd in v.get("side_data_list", []):
                if "rotation" in sd:
                    rot = int(float(sd["rotation"]))
        except (TypeError, ValueError):
            pass
        if abs(rot) % 180 == 90:
            w, h = h, w
        out.update(width=w, height=h, vcodec=v.get("codec_name", ""), pix_fmt=v.get("pix_fmt", ""))
        try:
            n, d = (v.get("r_frame_rate") or "0/1").split("/")
            out["fps"] = round(float(n) / float(d), 2) if float(d) else 0
        except (ValueError, ZeroDivisionError):
            pass
    out["has_video"] = v is not None
    return out


def make_thumb(m):
    mid, src, kind = m["id"], m["path"], m["kind"]
    try:
        if kind == "image" and Image is not None:
            try:
                im = ImageOps.exif_transpose(Image.open(src))
                im.thumbnail((480, 480))
                out = os.path.join(CACHE_DIR, f"{mid}.jpg")
                im.convert("RGB").save(out, quality=82)
                return os.path.basename(out)
            except Exception:
                pass                      # e.g. HEIC without plugin -> ffmpeg below
        if kind == "audio":
            out = os.path.join(CACHE_DIR, f"{mid}.png")
            cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", src, "-filter_complex",
                   "aformat=channel_layouts=mono,showwavespic=s=800x100:colors=0x3fd2a6", "-frames:v", "1", out]
        else:
            out = os.path.join(CACHE_DIR, f"{mid}.jpg")
            ss = [] if kind == "image" else ["-ss", f"{min(1.0, m['duration'] * 0.1):.2f}"]
            cmd = ["ffmpeg", "-y", "-loglevel", "error", *ss, "-i", src, "-frames:v", "1",
                   "-vf", "scale=480:-2", out]
        subprocess.run(cmd, capture_output=True, timeout=60)
        return os.path.basename(out) if os.path.isfile(out) else ""
    except Exception:
        return ""


def needs_proxy(m, p):
    ext = os.path.splitext(m["path"])[1].lower()
    if m["kind"] == "image":
        return ext not in BROWSER_IMG
    if m["kind"] == "audio":
        return ext not in BROWSER_AUD
    ok_codec = p["vcodec"] in ("h264", "vp8", "vp9") and p["pix_fmt"] in ("yuv420p", "yuvj420p")
    return not (ext in BROWSER_VID and ok_codec and max(p["width"], p["height"]) <= 1920 and p["bit_rate"] < 12e6)


def finish_register(mid, path, name, source=""):
    ext = os.path.splitext(path)[1].lower()
    p = probe(path)
    if not p:
        os.remove(path)
        raise ValueError("ffprobe can't read this file (unsupported or corrupt)")
    if ext in IMAGE_EXT:
        kind = "image"
    elif p["has_video"]:
        kind = "video"
    elif p["has_audio"]:
        kind = "audio"
    else:
        os.remove(path)
        raise ValueError("No video, image or audio found in this file")
    m = {"id": mid, "name": name, "kind": kind, "path": path, "size": os.path.getsize(path),
         "duration": p["duration"] if kind != "image" else 5.0, "width": p["width"], "height": p["height"],
         "fps": p["fps"], "has_audio": p["has_audio"] and kind != "image", "added": time.time(),
         "source": source, "thumb": "", "proxy": "none", "proxy_file": ""}
    m["thumb"] = make_thumb(m)
    with LOCK:
        MEDIA[mid] = m
        save_media()
    if needs_proxy(m, p):
        start_proxy(m)
    return m


def register_file(src, name=None, move=False, source=""):
    mid = uuid.uuid4().hex[:10]
    name = name or os.path.basename(src)
    dest = os.path.join(MEDIA_DIR, f"{mid}_{safe_name(name)}")
    (shutil.move if move else shutil.copy2)(src, dest)
    return finish_register(mid, dest, name, source)


def start_proxy(m):
    j = new_job("proxy", f"Preparing {m['name']}", media=m["id"])
    m["proxy"] = "pending"
    threading.Thread(target=_proxy_worker, args=(j, m), daemon=True).start()


def _proxy_worker(j, m):
    kind, mid, src = m["kind"], m["id"], m["path"]
    if kind == "video":
        out = os.path.join(CACHE_DIR, f"{mid}_proxy.mp4")
        cmd = ff_base() + ["-i", src, "-vf", "scale=-2:'min(720,ih)'", "-c:v", "libx264", "-preset", "ultrafast",
                           "-crf", "28", "-pix_fmt", "yuv420p", "-g", "30", "-c:a", "aac", "-b:a", "128k",
                           "-movflags", "+faststart", out]
    elif kind == "audio":
        out = os.path.join(CACHE_DIR, f"{mid}_proxy.m4a")
        cmd = ff_base() + ["-i", src, "-vn", "-c:a", "aac", "-b:a", "160k", out]
    else:
        out = os.path.join(CACHE_DIR, f"{mid}_proxy.jpg")
        cmd = ff_base() + ["-i", src, "-frames:v", "1", out]
    ok = run_ff(j, cmd, m["duration"] or 1)
    with LOCK:
        m["proxy"] = "ready" if ok and os.path.isfile(out) else "failed"
        m["proxy_file"] = os.path.basename(out) if m["proxy"] == "ready" else ""
        save_media()
    if not ok and os.path.isfile(out):
        os.remove(out)
    finish_job(j, ok)


def delete_media(mid):
    with LOCK:
        m = MEDIA.pop(mid, None)
        save_media()
    if not m:
        return False
    for f in (m["path"], os.path.join(CACHE_DIR, m.get("thumb") or "_"), os.path.join(CACHE_DIR, m.get("proxy_file") or "_")):
        try:
            os.remove(f)
        except OSError:
            pass
    return True


# ══════════════════════════════════════════════════════════
# JOBS
# ══════════════════════════════════════════════════════════
def new_job(kind, title, **extra):
    with LOCK:
        j = {"id": uuid.uuid4().hex[:8], "kind": kind, "title": title, "status": "queued", "progress": 0.0,
             "message": "", "result": None, "t0": time.time(), **extra}
        JOBS[j["id"]] = j
        done = sorted((x for x in JOBS.values() if x["status"] in ("done", "failed", "cancelled")),
                      key=lambda x: x["t0"])
        for old in done[:-30]:
            JOBS.pop(old["id"], None)
    return j


def finish_job(j, ok, result=None, message=""):
    if j["status"] == "cancelled":
        return
    j["status"] = "done" if ok else "failed"
    j["progress"] = 1.0 if ok else j["progress"]
    if result is not None:
        j["result"] = result
    if message:
        j["message"] = message


def ff_base():
    return ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-progress", "pipe:1", "-nostats"]


def run_ff(job, cmd, total):
    """Run ffmpeg, feeding job['progress']. Returns True on success."""
    with FF_SLOT:
        if job["status"] == "cancelled":
            return False
        job["status"] = "running"
        try:
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
        except OSError as e:
            job["status"], job["message"] = "failed", str(e)
            return False
        PROCS[job["id"]] = p
        tail = []
        for line in p.stdout:
            line = line.strip()
            if line.startswith(("out_time_us=", "out_time_ms=")):
                try:
                    job["progress"] = min(0.99, int(line.split("=")[1]) / 1e6 / max(total, 0.01))
                except ValueError:
                    pass
            elif re.match(r"^[a-z_0-9]+=", line):
                continue
            elif line:
                tail = (tail + [line])[-6:]
        p.wait()
        PROCS.pop(job["id"], None)
        if job["status"] == "cancelled":
            return False
        if p.returncode == 0:
            return True
        job["status"], job["message"] = "failed", "\n".join(tail) or f"ffmpeg exited with {p.returncode}"
        return False


def cancel_job(jid):
    j = JOBS.get(jid)
    if not j or j["status"] in ("done", "failed", "cancelled"):
        return False
    j["status"] = "cancelled"
    p = PROCS.get(jid)
    if p:
        p.terminate()
    return True


# ══════════════════════════════════════════════════════════
# YT-DLP IMPORT  (same client-fallback idea as music3.py)
# ══════════════════════════════════════════════════════════
AUDIO_Q = {"best": "0", "good": "5", "low": "9"}
VIDEO_H = {"best": None, "1080p": 1080, "720p": 720, "480p": 480, "360p": 360}
PLAYER_CLIENTS = [None, "tv", "web_safari", "ios", "android"]


def search_youtube(query, n=10):
    r = subprocess.run(["yt-dlp", f"ytsearch{n}:{query}", "--flat-playlist", "--dump-json", "--no-warnings"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError((r.stderr.strip().splitlines() or ["search failed"])[-1])
    hits = []
    for line in r.stdout.splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("id"):
            hits.append({"id": d["id"], "title": d.get("title") or "Untitled", "duration": d.get("duration"),
                         "uploader": d.get("uploader") or d.get("channel") or "",
                         "url": f"https://www.youtube.com/watch?v={d['id']}",
                         "thumb": f"https://i.ytimg.com/vi/{d['id']}/mqdefault.jpg"})
    return hits


def ytdlp_cmd(url, kind, quality, outdir, client):
    cmd = ["yt-dlp", url, "--no-playlist", "-N", "4", "--restrict-filenames", "--newline",
           "-o", os.path.join(outdir, "%(title).80s_%(id)s.%(ext)s")]
    js = "node" if shutil.which("node") else ("deno" if shutil.which("deno") else "")
    if js:
        cmd += ["--js-runtimes", js]
    if client:
        cmd += ["--extractor-args", f"youtube:player_client={client}"]
    ck = os.path.join(HOME, "cookies.txt")
    if os.path.isfile(ck):
        cmd += ["--cookies", ck]
    if kind == "audio":
        cmd += ["-f", "bestaudio/best", "-x", "--audio-format", "mp3", "--audio-quality", AUDIO_Q.get(quality, "0")]
    else:
        cap = VIDEO_H.get(quality)
        f = f"bv[height<={cap}]+ba/b[height<={cap}]" if cap else "bv+ba/b"
        cmd += ["-f", f, "-S", f"res:{cap},vcodec:h264,acodec:m4a" if cap else "res,vcodec:h264,acodec:m4a",
                "--merge-output-format", "mp4"]
    return cmd


def download_media(url, kind, quality, on_line=None):
    """Download with yt-dlp, trying each player client. Returns the new media entry."""
    if not shutil.which("yt-dlp"):
        raise RuntimeError("yt-dlp is not installed (pip install -U yt-dlp)")
    tmp = os.path.join(TMP_DIR, "dl_" + uuid.uuid4().hex[:8])
    os.makedirs(tmp, exist_ok=True)
    last = ""
    try:
        for i, client in enumerate(PLAYER_CLIENTS, 1):
            label = client or "default"
            if on_line:
                on_line(None, f"Attempt {i}/{len(PLAYER_CLIENTS)} (client: {label})")
            p = subprocess.Popen(ytdlp_cmd(url, kind, quality, tmp, client), stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, text=True, bufsize=1)
            for line in p.stdout:
                line = line.strip()
                m = re.search(r"\[download\]\s+([\d.]+)%", line)
                if m and on_line:
                    on_line(float(m.group(1)) / 100, line)
                elif line:
                    last = line
            p.wait()
            files = [os.path.join(tmp, f) for f in os.listdir(tmp)
                     if os.path.splitext(f)[1].lower() in ALL_EXT]
            if p.returncode == 0 and files:
                src = max(files, key=os.path.getsize)
                title = re.sub(r"_[\w-]{11}(?=\.\w+$)", "", os.path.basename(src)).replace("_", " ")
                return register_file(src, name=title, move=True, source=url)
        raise RuntimeError(last or "All clients failed. If you see HTTP 429 or a bot check, change IP or add ~/cookies.txt")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def import_job(url, kind, quality):
    j = new_job("import", "Downloading " + (url[:60] + "..." if len(url) > 60 else url))

    def work():
        with FF_SLOT:
            if j["status"] == "cancelled":
                return
            j["status"] = "running"

        def on_line(frac, line):
            if frac is not None:
                j["progress"] = min(0.98, frac)
            j["message"] = line[-120:]
        try:
            m = download_media(url, kind, quality, on_line)
            j["title"] = f"Imported {m['name']}"
            finish_job(j, True, {"media": m["id"]})
        except Exception as e:
            finish_job(j, False, message=str(e))
    threading.Thread(target=work, daemon=True).start()
    return j


# ══════════════════════════════════════════════════════════
# RENDER ENGINE  (project JSON -> one ffmpeg command)
# ══════════════════════════════════════════════════════════
def atempo_chain(f):
    parts = []
    while f > 2.0:
        parts.append("atempo=2.0"); f /= 2.0
    while f < 0.5:
        parts.append("atempo=0.5"); f /= 0.5
    parts.append(f"atempo={f:.4f}")
    return ",".join(parts)


def esc_path(p):
    return p.replace("\\", "/").replace(":", "\\:").replace("'", "")


def build_render(project, opts, out_path, tag="x"):
    """Returns (cmd, total_seconds, temp_files). Raises ValueError for unusable projects."""
    cv = project.get("canvas") or {}
    sc = num(opts.get("scale"), 1.0, 0.2, 1.0)
    W, H = even(num(cv.get("w"), 1920, 64, 4096) * sc), even(num(cv.get("h"), 1080, 64, 4096) * sc)
    FPS = int(num(cv.get("fps"), 30, 5, 60))
    fmt = opts.get("format", "mp4")
    crf = int(num(opts.get("crf"), 23, 14, 36))
    want_v, want_a = fmt != "mp3", fmt in ("mp4", "webm", "mp3")
    bg = color(project.get("bg"), "#000000").replace("#", "0x")

    clips = []
    for c in project.get("clips") or []:
        c = dict(c)
        c["start"], c["dur"] = num(c.get("start"), 0, 0, 1e5), num(c.get("dur"), 0, 0.05, 1e5)
        c["speed"] = num(c.get("speed"), 1.0, 0.25, 4.0)
        if c.get("type") == "text":
            if str((c.get("text") or {}).get("content", "")).strip():
                clips.append(c)
            continue
        m = MEDIA.get(c.get("media"))
        if not m or not os.path.isfile(m["path"]):
            continue
        c["_m"] = m
        clips.append(c)
    if not clips:
        raise ValueError("Timeline is empty (or its media was deleted)")
    total = max(c["start"] + c["dur"] for c in clips)
    frame_at = num(opts.get("frame_at"), 0, 0, total)
    if fmt == "png":
        total = max(total, frame_at + 0.1)

    inp, chains, tmp_files = [], [], []
    inp += ["-f", "lavfi", "-i", f"color=c={bg}:s={W}x{H}:r={FPS}:d={total:.3f}"]
    n_in = 1
    audio_labels = []

    def add_input(c):
        nonlocal n_in
        m = c["_m"]
        if m["kind"] == "image":
            inp.extend(["-loop", "1", "-framerate", str(FPS), "-t", f"{c['dur']:.3f}", "-i", m["path"]])
        else:
            inp.extend(["-ss", f"{num(c.get('in'), 0, 0, 1e6):.3f}", "-t", f"{c['dur'] * c['speed']:.3f}",
                        "-i", m["path"]])
        n_in += 1
        return n_in - 1

    def audio_chain(c, idx):
        fx_vol = num(c.get("volume"), 1.0, 0, 4.0)
        f = ["asetpts=PTS-STARTPTS"]
        if abs(c["speed"] - 1.0) > 1e-3:
            f.append(atempo_chain(c["speed"]))
        f.append(f"volume={fx_vol:.3f}")
        fi, fo = num(c.get("fadeIn"), 0, 0, c["dur"]), num(c.get("fadeOut"), 0, 0, c["dur"])
        if fi > 0:
            f.append(f"afade=t=in:st=0:d={fi:.3f}")
        if fo > 0:
            f.append(f"afade=t=out:st={max(0, c['dur'] - fo):.3f}:d={fo:.3f}")
        ms = int(c["start"] * 1000)
        if ms > 0:
            f.append(f"adelay={ms}|{ms}")
        f.append("aresample=44100,aformat=channel_layouts=stereo")
        lab = f"a{idx}"
        chains.append(f"[{idx}:a]" + ",".join(f) + f"[{lab}]")
        audio_labels.append(lab)

    cur = "[0:v]"
    nv = 0
    if want_v:
        order = {"main": 0, "overlay": 1}
        vis = sorted([c for c in clips if c.get("type") in ("video", "image") and c.get("track") in order],
                     key=lambda c: (order[c["track"]], c["start"]))
        for c in vis:
            idx = add_input(c)
            fx, tf = c.get("fx") or {}, c.get("tf") or {}
            f = []
            if c["type"] == "video":
                f += [f"setpts=(PTS-STARTPTS)/{c['speed']:.4f}", f"fps={FPS}"]
            else:
                f.append("setpts=PTS-STARTPTS")
            if tf.get("flip"):
                f.append("hflip")
            S = num(tf.get("scale"), 1.0, 0.05, 8.0)
            pw, ph = even(W * S), even(H * S)
            if tf.get("fit") == "cover":
                f += [f"scale={pw}:{ph}:force_original_aspect_ratio=increase", f"crop='min(iw,{pw})':'min(ih,{ph})'"]
            else:
                f.append(f"scale={pw}:{ph}:force_original_aspect_ratio=decrease:force_divisible_by=2")
            b, ct, sa = num(fx.get("brightness"), 0, -100, 100) / 100, num(fx.get("contrast"), 100, 0, 300) / 100, \
                num(fx.get("saturation"), 100, 0, 300) / 100
            if fx.get("grayscale"):
                sa = 0
            if (b, ct, sa) != (0, 1, 1):
                f.append(f"eq=brightness={b:.3f}:contrast={ct:.3f}:saturation={sa:.3f}")
            hue = num(fx.get("hue"), 0, -180, 180)
            if hue:
                f.append(f"hue=h={hue:.1f}")
            if fx.get("sepia"):
                f.append("colorchannelmixer=.393:.769:.189:0:.349:.686:.168:0:.272:.534:.131")
            if fx.get("negative"):
                f.append("negate")
            sh = num(fx.get("sharpen"), 0, 0, 100)
            if sh:
                f.append(f"unsharp=5:5:{sh / 50:.2f}:5:5:0")
            bl = num(fx.get("blur"), 0, 0, 40) * sc
            if bl:
                f.append(f"gblur=sigma={bl:.2f}")
            vg = num(fx.get("vignette"), 0, 0, 100)
            if vg:
                f.append(f"vignette=angle=PI/2-{vg / 100:.3f}*(PI/2-PI/8)")
            f.append("format=rgba")
            rot = num(tf.get("rot"), 0, -360, 360)
            if rot:
                f.append(f"rotate={rot:.2f}*PI/180:ow=rotw({rot:.2f}*PI/180):oh=roth({rot:.2f}*PI/180):c=none")
            op = num(tf.get("opacity"), 1.0, 0, 1)
            if op < 1:
                f.append(f"colorchannelmixer=aa={op:.3f}")
            fi, fo = num(c.get("fadeIn"), 0, 0, c["dur"]), num(c.get("fadeOut"), 0, 0, c["dur"])
            if fi > 0:
                f.append(f"fade=t=in:st=0:d={fi:.3f}:alpha=1")
            if fo > 0:
                f.append(f"fade=t=out:st={max(0, c['dur'] - fo):.3f}:d={fo:.3f}:alpha=1")
            f.append(f"setpts=PTS+{c['start']:.3f}/TB")
            chains.append(f"[{idx}:v]" + ",".join(f) + f"[v{nv}]")
            px, py = num(tf.get("x"), 0, -200, 200) / 100 * W, num(tf.get("y"), 0, -200, 200) / 100 * H
            nxt = f"[o{nv}]"
            chains.append(f"{cur}[v{nv}]overlay=x='(W-w)/2+{px:.1f}':y='(H-h)/2+{py:.1f}':eof_action=pass:"
                          f"enable='between(t,{c['start']:.3f},{c['start'] + c['dur']:.3f})'{nxt}")
            cur = nxt
            nv += 1
            if want_a and c["type"] == "video" and c["_m"]["has_audio"] and not c.get("muted"):
                audio_chain(c, idx)

        ff_bold, ff_reg = find_font("bold"), find_font("regular")
        for n, c in enumerate(sorted([c for c in clips if c.get("type") == "text"], key=lambda c: c["start"])):
            t, tf = c.get("text") or {}, c.get("tf") or {}
            tf_path = os.path.join(TMP_DIR, f"{tag}_t{n}.txt")
            with open(tf_path, "w", encoding="utf-8") as fh:
                fh.write(str(t.get("content", "")))
            tmp_files.append(tf_path)
            size = max(8, int(H * num(t.get("size"), 7, 1, 40) / 100))
            font = ff_bold if t.get("bold", True) else ff_reg
            px, py = num(tf.get("x"), 0, -200, 200) / 100 * W, num(tf.get("y"), 30, -200, 200) / 100 * H
            s, e = c["start"], c["start"] + c["dur"]
            parts = [f"textfile='{esc_path(tf_path)}'", "expansion=none", f"fontsize={size}",
                     f"fontcolor={color(t.get('color')).replace('#', '0x')}",
                     f"x='(w-text_w)/2+{px:.1f}'", f"y='(h-text_h)/2+{py:.1f}'",
                     f"enable='between(t,{s:.3f},{e:.3f})'"]
            if font:
                parts.insert(1, f"fontfile='{esc_path(font)}'")
            if num(t.get("bgOpacity"), 0, 0, 1) > 0:
                parts += ["box=1", f"boxcolor={color(t.get('bg'), '#000000').replace('#', '0x')}@{num(t.get('bgOpacity'), 0, 0, 1):.2f}",
                          f"boxborderw={max(4, size // 4)}"]
            ow = num(t.get("outline"), 0, 0, 20)
            if ow:
                parts += [f"borderw={max(1, int(ow * sc))}", f"bordercolor={color(t.get('outlineColor'), '#000000').replace('#', '0x')}"]
            fi, fo = num(c.get("fadeIn"), 0, 0, c["dur"]), num(c.get("fadeOut"), 0, 0, c["dur"])
            if fi > 0 or fo > 0:
                parts.append(f"alpha='min(1,max(0,(t-{s:.3f})/{max(fi, 0.01):.3f}))*min(1,max(0,({e:.3f}-t)/{max(fo, 0.01):.3f}))'")
            nxt = f"[x{n}]"
            chains.append(f"{cur}drawtext=" + ":".join(parts) + nxt)
            cur = nxt

        fin = {"png": "format=rgb24", "gif": "fps=15,scale=480:-2:flags=lanczos,split[s0][s1];[s0]palettegen[p];[s1][p]paletteuse"}
        if fmt == "gif":
            chains.append(f"{cur}{fin['gif']}[vout]")
        else:
            chains.append(f"{cur}{fin.get(fmt, 'format=yuv420p')}[vout]")
    else:   # audio only: still need inputs for audio clips
        for c in clips:
            if c.get("type") in ("video", "audio") and c["_m"]["has_audio"] and not c.get("muted"):
                audio_chain(c, add_input(c))

    if want_v and want_a:        # audio clips (music) that are not on a video track
        for c in clips:
            if c.get("type") == "audio" and not c.get("muted"):
                audio_chain(c, add_input(c))
    if want_a:
        inp += ["-f", "lavfi", "-t", f"{total:.3f}", "-i", "anullsrc=r=44100:cl=stereo"]
        sil = n_in
        n_in += 1
        # audio-only mode added its clip inputs after the base color input: that is fine, indices were taken live
        chains.append(f"[{sil}:a]" + "".join(f"[{l}]" for l in audio_labels) +
                      f"amix=inputs={1 + len(audio_labels)}:duration=first:normalize=0,alimiter=limit=0.97[aout]")

    cmd = ff_base() + inp + ["-filter_complex", ";".join(chains)]
    if fmt == "mp4":
        cmd += ["-map", "[vout]", "-map", "[aout]", "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf),
                "-pix_fmt", "yuv420p", "-r", str(FPS), "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"]
    elif fmt == "webm":
        cmd += ["-map", "[vout]", "-map", "[aout]", "-c:v", "libvpx-vp9", "-crf", str(crf + 8), "-b:v", "0",
                "-row-mt", "1", "-c:a", "libopus", "-b:a", "128k"]
    elif fmt == "gif":
        cmd += ["-map", "[vout]"]
    elif fmt == "png":
        cmd += ["-map", "[vout]", "-ss", f"{frame_at:.3f}", "-frames:v", "1"]
    elif fmt == "mp3":
        cmd += ["-map", "[aout]", "-c:a", "libmp3lame", "-q:a", "2"]
    else:
        raise ValueError(f"Unknown format {fmt}")
    if fmt != "png":
        cmd += ["-t", f"{total:.3f}"]
    cmd.append(out_path)
    return cmd, (0.1 if fmt == "png" else total), tmp_files


def unique_export(name, ext):
    base = safe_name(name, "project")
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    p = os.path.join(EXPORT_DIR, f"{base}_{stamp}.{ext}")
    n = 2
    while os.path.exists(p):
        p = os.path.join(EXPORT_DIR, f"{base}_{stamp}_{n}.{ext}")
        n += 1
    return p


def render_project(job, project, opts):
    fmt = opts.get("format", "mp4")
    ext = {"png": "png", "gif": "gif", "mp3": "mp3", "webm": "webm"}.get(fmt, "mp4")
    out = unique_export(project.get("name") or "project", ext)
    tmp = []
    try:
        cmd, total, tmp = build_render(project, opts, out, tag=job["id"])
        ok = run_ff(job, cmd, total)
    except ValueError as e:
        finish_job(job, False, message=str(e))
        return None
    finally:
        for t in tmp:
            try:
                os.remove(t)
            except OSError:
                pass
    if ok and os.path.isfile(out):
        finish_job(job, True, {"file": os.path.basename(out), "path": out, "size": os.path.getsize(out)})
        return out
    if os.path.isfile(out):
        os.remove(out)
    if job["status"] == "running":
        finish_job(job, False, message="Render failed")
    return None


# ══════════════════════════════════════════════════════════
# PROJECTS
# ══════════════════════════════════════════════════════════
def proj_path(pid):
    return os.path.join(PROJ_DIR, pid + ".json") if re.fullmatch(r"[0-9a-f]{8,12}", pid or "") else None


def load_project(pid):
    p = proj_path(pid)
    try:
        with open(p) as f:
            return json.load(f)
    except (OSError, TypeError, ValueError):
        return None


def save_project(pr):
    p = proj_path(pr.get("id"))
    if not p:
        raise ValueError("bad project id")
    pr["updated"] = time.time()
    tmp = p + ".tmp"
    with open(tmp, "w") as f:
        json.dump(pr, f)
    os.replace(tmp, p)
    return pr


def new_project(name="Untitled", canvas=None):
    pr = {"id": uuid.uuid4().hex[:10], "name": name or "Untitled", "created": time.time(),
          "canvas": canvas or {"w": 1920, "h": 1080, "fps": 30}, "bg": "#000000", "clips": []}
    return save_project(pr)


def list_projects():
    out = []
    for f in os.listdir(PROJ_DIR):
        if f.endswith(".json"):
            pr = load_project(f[:-5])
            if pr:
                out.append({"id": pr["id"], "name": pr.get("name", "Untitled"), "updated": pr.get("updated", 0),
                            "clips": len(pr.get("clips", []))})
    return sorted(out, key=lambda x: -x["updated"])


# ══════════════════════════════════════════════════════════
# HTTP SERVER
# ══════════════════════════════════════════════════════════
STATIC = {"/": ("index.html", "text/html; charset=utf-8"), "/app.css": ("app.css", "text/css; charset=utf-8"),
          "/app.js": ("app.js", "application/javascript; charset=utf-8")}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "ClipForge/" + VERSION

    def log_message(self, *a):
        pass

    # ---- plumbing
    def send_bytes(self, body, ctype, code=200, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, obj, code=200):
        self.send_bytes(json.dumps(obj).encode(), "application/json", code, {"Cache-Control": "no-store"})

    def read_json(self, limit=30_000_000):
        n = int(self.headers.get("Content-Length") or 0)
        if n > limit:
            raise ValueError("request too large")
        return json.loads(self.rfile.read(n) or b"{}")

    def serve_file(self, path, ctype=None, cache="public, max-age=86400", download=None):
        size = os.path.getsize(path)
        start, end, code = 0, size - 1, 200
        rng = self.headers.get("Range")
        if rng:
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m and (m.group(1) or m.group(2)):
                if m.group(1):
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else size - 1
                else:
                    start = max(0, size - int(m.group(2)))
                end = min(end, size - 1)
                if start > end or start >= size:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                code = 206
        length = end - start + 1
        self.send_response(code)
        self.send_header("Content-Type", ctype or mimetypes.guess_type(path)[0] or "application/octet-stream")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", cache)
        if code == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        if download:
            self.send_header("Content-Disposition", f'attachment; filename="{download}"')
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            left = length
            while left > 0:
                chunk = f.read(min(262144, left))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)

    def auth(self, q, path):
        if not TOKEN:
            return True
        if self.headers.get("Cookie", "").find("cf_token=" + TOKEN) >= 0:
            return True
        if (q.get("t") or [""])[0] == TOKEN:
            self.send_response(302)
            self.send_header("Set-Cookie", f"cf_token={TOKEN}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000")
            self.send_header("Location", path)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return False
        self.send_bytes(b"ClipForge: open the link printed in the terminal (it includes ?t=token).", "text/plain", 401)
        return False

    def guarded(self, fn):
        try:
            fn()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception as e:
            try:
                self.send_json({"error": str(e)}, 500)
            except Exception:
                pass

    def do_GET(self):
        self.guarded(self._get)

    def do_POST(self):
        self.guarded(self._post)

    def do_PUT(self):
        self.guarded(self._put)

    def do_DELETE(self):
        self.guarded(self._delete)

    # ---- GET
    def _get(self):
        u = urlparse(self.path)
        q, path = parse_qs(u.query), u.path
        if not self.auth(q, path):
            return
        if path in STATIC:
            name, ctype = STATIC[path]
            with open(os.path.join(WEB, name), "rb") as f:
                return self.send_bytes(f.read(), ctype, extra={"Cache-Control": "no-cache"})
        parts = path.strip("/").split("/")
        if path == "/api/status":
            return self.send_json({"version": VERSION, "tools": tool_report(), "termux": IS_TERMUX,
                                   "export_dir": EXPORT_DIR, "data_dir": DATA})
        if path == "/api/media":
            return self.send_json(sorted(MEDIA.values(), key=lambda m: -m["added"]))
        if path == "/api/projects":
            return self.send_json(list_projects())
        if len(parts) == 3 and parts[:2] == ["api", "projects"]:
            pr = load_project(parts[2])
            return self.send_json(pr) if pr else self.send_json({"error": "not found"}, 404)
        if path == "/api/jobs":
            return self.send_json(list(JOBS.values()))
        if path == "/api/exports":
            files = [{"name": f, "size": os.path.getsize(os.path.join(EXPORT_DIR, f)),
                      "time": os.path.getmtime(os.path.join(EXPORT_DIR, f))} for f in os.listdir(EXPORT_DIR)
                     if os.path.isfile(os.path.join(EXPORT_DIR, f))]
            return self.send_json(sorted(files, key=lambda x: -x["time"]))
        if path == "/api/search":
            return self.send_json(search_youtube((q.get("q") or [""])[0]))
        if len(parts) == 3 and parts[0] == "media" and parts[1] in MEDIA:
            m = MEDIA[parts[1]]
            if parts[2] == "file":
                return self.serve_file(m["path"])
            if parts[2] == "proxy":
                pf = os.path.join(CACHE_DIR, m.get("proxy_file") or "_")
                return self.serve_file(pf if os.path.isfile(pf) else m["path"], cache="no-cache")
            if parts[2] == "thumb":
                tp = os.path.join(CACHE_DIR, m.get("thumb") or "_")
                if os.path.isfile(tp):
                    return self.serve_file(tp)
                return self.send_json({"error": "no thumbnail"}, 404)
        if len(parts) == 2 and parts[0] == "exports":
            fp = os.path.join(EXPORT_DIR, os.path.basename(unquote(parts[1])))
            if os.path.isfile(fp):
                return self.serve_file(fp, download=os.path.basename(fp), cache="no-cache")
        if len(parts) == 2 and parts[0] == "font":
            fp = find_font("bold" if parts[1] == "bold" else "regular")
            if fp:
                return self.serve_file(fp)
        self.send_json({"error": "not found"}, 404)

    # ---- POST
    def _post(self):
        u = urlparse(self.path)
        path = u.path
        if TOKEN and ("cf_token=" + TOKEN) not in self.headers.get("Cookie", ""):
            return self.send_json({"error": "unauthorized"}, 401)
        parts = path.strip("/").split("/")
        if path == "/api/upload":
            name = unquote(self.headers.get("X-Filename", "upload.bin"))
            ext = os.path.splitext(name)[1].lower()
            if ext not in ALL_EXT:
                return self.send_json({"error": f"'{ext or name}' is not a supported media type"}, 400)
            n = int(self.headers.get("Content-Length") or 0)
            mid = uuid.uuid4().hex[:10]
            dest = os.path.join(MEDIA_DIR, f"{mid}_{safe_name(name)}")
            with open(dest, "wb") as f:
                left = n
                while left > 0:
                    chunk = self.rfile.read(min(1 << 20, left))
                    if not chunk:
                        break
                    f.write(chunk)
                    left -= len(chunk)
            try:
                return self.send_json(finish_register(mid, dest, name))
            except ValueError as e:
                return self.send_json({"error": str(e)}, 400)
        body = self.read_json()
        if path == "/api/projects":
            return self.send_json(new_project(body.get("name", "Untitled"), body.get("canvas")))
        if path == "/api/import":
            url = str(body.get("url", "")).strip()
            if not url.lower().startswith(("http://", "https://")):
                url = "https://" + url
            return self.send_json(import_job(url, body.get("kind", "video"), body.get("quality", "720p")))
        if path in ("/api/export", "/api/frame"):
            pr, opts = body.get("project") or {}, dict(body.get("opts") or {})
            if path == "/api/frame":
                opts["format"] = "png"
            opts.setdefault("format", "mp4")
            verb = "Snapshot of " if opts["format"] == "png" else "Rendering "
            j = new_job("export", verb + (pr.get("name") or "project"))
            threading.Thread(target=render_project, args=(j, pr, opts), daemon=True).start()
            return self.send_json(j)
        if len(parts) == 4 and parts[:2] == ["api", "jobs"] and parts[3] == "cancel":
            return self.send_json({"ok": cancel_job(parts[2])})
        self.send_json({"error": "not found"}, 404)

    def _put(self):
        parts = urlparse(self.path).path.strip("/").split("/")
        if TOKEN and ("cf_token=" + TOKEN) not in self.headers.get("Cookie", ""):
            return self.send_json({"error": "unauthorized"}, 401)
        if len(parts) == 3 and parts[:2] == ["api", "projects"]:
            pr = self.read_json()
            pr["id"] = parts[2]
            save_project(pr)
            return self.send_json({"ok": True, "updated": pr["updated"]})
        self.send_json({"error": "not found"}, 404)

    def _delete(self):
        parts = urlparse(self.path).path.strip("/").split("/")
        if TOKEN and ("cf_token=" + TOKEN) not in self.headers.get("Cookie", ""):
            return self.send_json({"error": "unauthorized"}, 401)
        if len(parts) == 3 and parts[:2] == ["api", "media"]:
            return self.send_json({"ok": delete_media(parts[2])})
        if len(parts) == 3 and parts[:2] == ["api", "projects"]:
            p = proj_path(parts[2])
            if p and os.path.isfile(p):
                os.remove(p)
            return self.send_json({"ok": True})
        if len(parts) == 3 and parts[:2] == ["api", "exports"]:
            fp = os.path.join(EXPORT_DIR, os.path.basename(unquote(parts[2])))
            if os.path.isfile(fp):
                os.remove(fp)
            return self.send_json({"ok": True})
        self.send_json({"error": "not found"}, 404)


def serve(host="127.0.0.1", port=8765, lan=False, open_browser=True):
    global TOKEN
    if lan:
        host = "0.0.0.0"
        TOKEN = TOKEN or secrets.token_urlsafe(9)
    httpd = None
    for p in range(port, port + 20):
        try:
            httpd = ThreadingHTTPServer((host, p), Handler)
            break
        except OSError:
            continue
    if not httpd:
        print(f"  {RED}✗ No free port near {port}.{R}")
        return
    httpd.daemon_threads = True
    httpd.request_queue_size = 64
    port = httpd.server_address[1]
    local = f"http://127.0.0.1:{port}" + (f"/?t={TOKEN}" if TOKEN else "")
    print(f"\n  {GRN}✓ ClipForge is running{R}\n  {B}{WHT}{local}{R}")
    if lan:
        print(f"  {B}{WHT}http://{local_ip()}:{port}/?t={TOKEN}{R}  {DIM}← open this on your other devices{R}")
    print(f"  {DIM}Exports → {EXPORT_DIR}{R}\n  {DIM}Ctrl+C to stop{R}\n")
    if open_browser:
        def opener():
            try:
                if shutil.which("termux-open-url"):
                    subprocess.run(["termux-open-url", local])
                else:
                    import webbrowser
                    webbrowser.open(local)
            except Exception:
                pass
        threading.Timer(0.8, opener).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print(f"\n  {DIM}Stopped.{R}")
    finally:
        httpd.server_close()


# ══════════════════════════════════════════════════════════
# CLI
# ══════════════════════════════════════════════════════════
def section(title):
    print(f"\n  {BLU}{'═' * 50}{R}\n  {B}{WHT}  {title}{R}\n  {BLU}{'═' * 50}{R}\n")


def ask(prompt, default=None):
    suffix = f" {DIM}[{default}]{R}" if default not in (None, "") else ""
    return input(f"  {CYN}{prompt}{suffix}:{R} ").strip() or default


def gradient(text, a=(91, 140, 255), b=(255, 95, 126)):
    n, out = max(1, len(text) - 1), ""
    for i, ch in enumerate(text):
        r, g, bl = (int(a[k] + (b[k] - a[k]) * i / n) for k in range(3))
        out += f"\033[38;2;{r};{g};{bl}m{ch}"
    return out + R


def bar(frac, width=28):
    n = int(frac * width)
    return f"{GRN}{'█' * n}{DIM}{'░' * (width - n)}{R} {int(frac * 100):>3}%"


def banner():
    os.system("clear" if os.name != "nt" else "cls")
    print(f"\n{BLU}{'═' * 54}{R}")
    print(f"  {B}{gradient('✂  C L I P F O R G E')}{R}  {DIM}v{VERSION} — local video & image editor{R}")
    print(f"{BLU}{'═' * 54}{R}")
    print(f"  {DIM}Library → {MEDIA_DIR}{R}\n  {DIM}Exports → {EXPORT_DIR}{R}\n")


def doctor():
    section("Doctor")
    t = tool_report()
    rows = [("ffmpeg", t["ffmpeg"], True, "Termux: pkg install ffmpeg | Mint: sudo apt install ffmpeg"),
            ("ffprobe", t["ffprobe"], True, "comes with ffmpeg"),
            ("yt-dlp", t["yt_dlp"], False, "pip install -U yt-dlp  (needed for 'Get media')"),
            ("node/deno", t["js_runtime"], False, "pkg install nodejs | sudo apt install nodejs  (YouTube challenges)"),
            ("Pillow", t["pillow"], False, "pkg install python-pillow | sudo apt install python3-pil  (nicer image thumbnails)"),
            ("text font", t["font"], False, "pkg install ttf-dejavu | sudo apt install fonts-dejavu-core  (needed for text clips)")]
    for name, ok, need, hint in rows:
        mark = f"{GRN}✓{R}" if ok else (f"{RED}✗{R}" if need else f"{YLW}•{R}")
        print(f"  {mark} {WHT}{name:<10}{R} {'' if ok else DIM + hint + R}")
    print(f"\n  {DIM}Platform: {'Termux' if IS_TERMUX else 'Linux'}   Library: {len(MEDIA)} files   "
          f"Projects: {len(list_projects())}{R}\n")


def cli_import(url=None):
    section("Get media from the web")
    raw = url or ask("URL or search term")
    if not raw:
        return
    if not raw.lower().startswith(("http://", "https://", "www.", "youtu.be/", "youtube.com/", "m.youtube.com/", "music.youtube.com/")):
        try:
            hits = search_youtube(raw, 8)
        except Exception as e:
            print(f"  {RED}✗ {e}{R}")
            return
        if not hits:
            print(f"  {YLW}No results.{R}")
            return
        for i, h in enumerate(hits, 1):
            d = h["duration"] or 0
            print(f"  {B}{CYN}{i:>2}{R}  {WHT}{h['title']}{R}\n      {DIM}{h['uploader']} · {int(d) // 60}:{int(d) % 60:02d}{R}")
        c = ask(f"Pick 1-{len(hits)} (blank = cancel)")
        if not c or not c.isdigit() or not 1 <= int(c) <= len(hits):
            return
        raw = hits[int(c) - 1]["url"]
    elif not raw.lower().startswith("http"):
        raw = "https://" + raw
    kind = (ask("Type (audio/video)", "video") or "video").lower()
    opts = AUDIO_Q if kind == "audio" else VIDEO_H
    print(f"  {DIM}Qualities: {', '.join(opts)}{R}")
    quality = (ask("Quality", "best" if kind == "audio" else "720p") or "").lower()
    if quality not in opts:
        quality = "best" if kind == "audio" else "720p"

    def on_line(frac, line):
        if frac is None:
            print(f"  {DIM}{line}{R}")
        else:
            print(f"\r  {bar(frac)}", end="", flush=True)
    try:
        m = download_media(raw, kind, quality, on_line)
        print(f"\n  {GRN}✓ Added to library: {m['name']}{R}  {DIM}({m['kind']}, {m['duration']:.0f}s){R}\n")
    except Exception as e:
        print(f"\n  {RED}✗ {e}{R}\n")


def cli_library():
    section("Library")
    if not MEDIA:
        print(f"  {DIM}Empty. Use 'Get media' or upload files in the editor.{R}\n")
    icons = {"video": f"{BLU}▶{R}", "image": f"{MAG}◼{R}", "audio": f"{GRN}♪{R}"}
    for m in sorted(MEDIA.values(), key=lambda x: -x["added"]):
        res = f" {m['width']}×{m['height']}" if m["width"] else ""
        print(f"  {icons[m['kind']]} {WHT}{m['name'][:46]:<46}{R} {DIM}{m['duration']:>6.1f}s{res}  {m['size'] / 1e6:.1f} MB{R}")
    print()


def cli_render(ref=None):
    section("Render a project")
    projs = list_projects()
    if not projs:
        print(f"  {YLW}No projects yet. Make one in the editor first.{R}\n")
        return
    if ref:
        hit = next((p for p in projs if p["id"] == ref or p["name"].lower() == ref.lower()), None)
    else:
        for i, p in enumerate(projs, 1):
            print(f"  {CYN}{i:>2}{R}  {p['name']}  {DIM}{p['clips']} clips · {datetime.fromtimestamp(p['updated']):%Y-%m-%d %H:%M}{R}")
        c = ask("Pick a project number")
        hit = projs[int(c) - 1] if c and c.isdigit() and 1 <= int(c) <= len(projs) else None
    if not hit:
        print(f"  {YLW}Not found.{R}\n")
        return
    fmt = (ask("Format (mp4/webm/gif/mp3)", "mp4") or "mp4").lower()
    scale = {"1080": 1.0, "720": 0.667, "480": 0.444}.get(ask("Size (1080/720/480 = % of canvas)", "1080"), 1.0)
    job = new_job("export", "cli")
    pr = load_project(hit["id"])
    th = threading.Thread(target=render_project, args=(job, pr, {"format": fmt, "scale": scale, "crf": 23}), daemon=True)
    th.start()
    while th.is_alive():
        print(f"\r  {bar(job['progress'])}", end="", flush=True)
        time.sleep(0.3)
    print()
    if job["status"] == "done":
        print(f"  {GRN}✓ Saved → {job['result']['path']}{R}\n")
    else:
        print(f"  {RED}✗ {job['message']}{R}\n")


def menu():
    while True:
        banner()
        for k, label in (("1", "Open the editor (web)"), ("2", "Open the editor for other devices (LAN + token)"),
                         ("3", "Get media from the web (yt-dlp)"), ("4", "Library"),
                         ("5", "Render a project"), ("6", "Doctor"), ("0", "Quit")):
            print(f"  {CYN}{k}{R}  {label}")
        c = ask("\n  Choose")
        if c in (None, "0", "q"):
            break
        if c == "1":
            serve()
        elif c == "2":
            serve(lan=True)
        elif c == "3":
            cli_import()
        elif c == "4":
            cli_library()
        elif c == "5":
            cli_render()
        elif c == "6":
            doctor()
        else:
            continue
        input(f"\n  {DIM}Press Enter to return to the menu...{R}")
    print(f"\n  {GRN}Catch you later!{R}\n")


def main():
    ap = argparse.ArgumentParser(description="ClipForge - local video/image editor")
    ap.add_argument("--data", help="data folder (default ~/ClipForge)")
    sub = ap.add_subparsers(dest="cmd")
    s = sub.add_parser("serve", help="start the web editor")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--lan", action="store_true", help="listen on your network (adds an access token)")
    s.add_argument("--no-open", action="store_true")
    i = sub.add_parser("import", help="download a URL into the library")
    i.add_argument("url", nargs="?")
    r = sub.add_parser("render", help="render a saved project")
    r.add_argument("project", nargs="?")
    sub.add_parser("doctor")
    a = ap.parse_args()
    init_dirs(a.data)
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        print(f"\n  {RED}✗ ffmpeg/ffprobe not found.{R}  Termux: pkg install ffmpeg | Mint: sudo apt install ffmpeg\n")
        sys.exit(1)
    if a.cmd == "serve":
        serve(port=a.port, lan=a.lan, open_browser=not a.no_open)
    elif a.cmd == "import":
        cli_import(a.url)
    elif a.cmd == "render":
        cli_render(a.project)
    elif a.cmd == "doctor":
        doctor()
    else:
        menu()


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        print(f"\n\n  {GRN}Catch you later!{R}\n")
