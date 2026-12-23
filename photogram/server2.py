"""Photogram 2 - LAN media library. Flask + SQLite + Waitress, with a built-in interactive launcher.

Install:  pip install flask waitress            (required)
          pip install pillow                     (optional: photo thumbnails)
          pkg/apt install ffmpeg                 (optional: video thumbnails, MKV/MOV playback)
Run:      python server2.py            (asks questions, shows a menu)
          python server2.py --yes      (no questions, uses saved settings)
          python server2.py --setup    (ask the setup questions again)

Folder layout:  server2.py  +  web/ (page.html, login.html, base.css, login.css, page.css, app.js)
Settings you answer are saved in photogram_config.json next to this file.
Environment variables still work as before (HOST, PORT, DATA_DIR, INVITE_CODE, SECRET_KEY,
MAX_FILE_GB, SECURE_COOKIES, IMPORT_DIR, IMPORT_MODE, DEFAULT_QUOTA_GB).
The first account created (or the oldest existing one) is the admin.
"""
import hashlib, hmac, json, logging, os, re, secrets, shutil, socket, sqlite3, subprocess, sys, threading, time, uuid

# ======================================================================
#  INTERACTIVE SETUP (runs before anything else reads its settings)
# ======================================================================
HERE = os.path.dirname(os.path.abspath(__file__))
CFG_PATH = os.path.join(HERE, "photogram_config.json")
CFG_DEFAULTS = {"data_dir": HERE, "import_dir": "", "import_mode": "move", "port": "5000",
                "quota_gb": "0", "max_file_gb": "50", "invite": "", "last_import": "",
                "import_dirs": [], "auto_scan_min": "0", "group_series": "yes", "photos": "yes",
                "photo_quality": "80", "photo_maxside": "0", "photo_fullscreen": "yes", "drive_mounts": []}
MEDIA_EXT = (".mp4", ".mov", ".webm", ".mkv", ".mp3", ".m4a", ".wav", ".ogg", ".flac",
             ".jpg", ".jpeg", ".png", ".gif", ".webp")
INTERACTIVE = sys.stdin.isatty() and "--yes" not in sys.argv

def cfg_load():
    cfg = dict(CFG_DEFAULTS); found = False
    try:
        with open(CFG_PATH) as f: cfg.update(json.load(f)); found = True
    except (OSError, ValueError): pass
    cfg["import_dirs"] = [d for d in (cfg.get("import_dirs") or []) if isinstance(d, str)]
    return cfg, found

def cfg_save(cfg):
    with open(CFG_PATH, "w") as f: json.dump(cfg, f, indent=2)

def say_ask(label, cur, hint=""):
    if hint: print(f"   {hint}")
    v = input(f"{label}\n   [Enter = {cur or 'automatic'}]: ").strip()
    print()
    return v or cur

def browse(start):
    """Pick a folder by number, no typing needed."""
    p = os.path.abspath(os.path.expanduser(start or "~"))
    while True:
        try: names = os.listdir(p)
        except OSError as e:
            print(f"   Can't open that ({e})."); p = os.path.dirname(p) or "/"; continue
        subs = sorted(d for d in names if not d.startswith(".") and os.path.isdir(os.path.join(p, d)))
        nfiles = sum(1 for n in names if n.lower().endswith(MEDIA_EXT) and os.path.isfile(os.path.join(p, n)))
        print(f"\n  Folder: {p}\n  ({nfiles} media files directly in here)")
        for i, d in enumerate(subs, 1): print(f"   {i}) {d}/")
        print("   u) go up     .) USE THIS FOLDER     q) cancel     or paste a full path")
        c = input("  > ").strip()
        if c == ".": return p
        if c.lower() == "q": return None
        if c.lower() == "u": p = os.path.dirname(p) or "/"
        elif c.isdigit() and 1 <= int(c) <= len(subs): p = os.path.join(p, subs[int(c) - 1])
        elif c:
            q = os.path.abspath(os.path.expanduser(c))
            if os.path.isdir(q): p = q
            else: print("   Not a folder.")

SKIP_FS = {"tmpfs", "proc", "sysfs", "devtmpfs", "devpts", "overlay", "squashfs", "cgroup", "cgroup2",
           "fuse.portal", "fuse.gvfsd-fuse", "autofs", "binfmt_misc", "efivarfs", "securityfs"}
DRIVE_ROOTS = ("/media/", "/run/media/", "/mnt/", "/Volumes/", "/storage/")

def list_drives():
    """Find external drives (USB sticks, SSDs, SD cards). Returns [(mount, label, total, free, fstype)]."""
    out = []
    if os.name == "nt":
        import string
        sysd = os.environ.get("SystemDrive", "C:").upper()[:2]
        for L in string.ascii_uppercase:
            m = L + ":\\"
            if L + ":" != sysd and os.path.exists(m):
                try: u = shutil.disk_usage(m)
                except OSError: continue
                out.append((m, L + ":", u.total, u.free, ""))
        return out
    cands, seen = [], set()
    try:
        for ln in open("/proc/mounts").read().splitlines():
            parts = ln.split()
            if len(parts) >= 3 and parts[2] not in SKIP_FS: cands.append((parts[1].replace("\\040", " "), parts[2]))
    except OSError:                                    # macOS and others: look for mount points
        for r in DRIVE_ROOTS:
            try: cands += [(os.path.join(r, d), "") for d in os.listdir(r) if os.path.ismount(os.path.join(r, d))]
            except OSError: pass
    for mnt, fs in cands:
        if mnt in seen or not (mnt + "/").startswith(DRIVE_ROOTS) or mnt.startswith(("/storage/emulated", "/storage/self")): continue
        if os.path.realpath(mnt) == "/": continue
        try: u = shutil.disk_usage(mnt)
        except OSError: continue
        if u.total <= 0: continue
        seen.add(mnt); out.append((mnt, os.path.basename(mnt.rstrip("/")) or mnt, u.total, u.free, fs))
    return out

def gb(n): return f"{n / 1024**3:.1f} GB"

def on_external(path):
    """True if path lives on an external drive, so it must be linked and never moved."""
    try: rp = os.path.realpath(path) + os.sep
    except OSError: return False
    return any(rp.startswith(d[0].rstrip("/\\") + os.sep) for d in list_drives())

def choose_drive(cfg):
    """Link media from external drives. Files stay on the drive; only small shortcuts go in the library."""
    cfg.setdefault("drive_mounts", [])
    while True:
        drives = [d for d in list_drives() if os.access(d[0], os.R_OK)]
        print("   External drives (USB stick, SSD, SD card). Photogram LINKS to their media, it never copies or moves it:")
        if not drives:
            print("   none found. Plug the drive in and make sure it is mounted, then run setup again.")
            print("   (Termux on Android cannot use external drives. Use the PC for that.)\n"); return
        for i, (m, lab, tot, free, fs) in enumerate(drives, 1):
            print(f"   {i}) {lab}   {gb(free)} free of {gb(tot)}   {fs or ''}   {m}")
        c = input("   Number of a drive to link from [Enter = skip/finished]: ").strip(); print()
        if not (c.isdigit() and 1 <= int(c) <= len(drives)): return
        m = drives[int(c) - 1][0]; pth = m
        if input("   Link the whole drive, or one folder? [Enter = whole drive, B = browse]: ").strip().lower() == "b":
            pth = browse(m)
        print()
        if not pth: continue
        if pth != cfg["import_dir"] and pth not in cfg["import_dirs"]: cfg["import_dirs"].append(pth)
        if m not in cfg["drive_mounts"]: cfg["drive_mounts"].append(m)
        cfg["import_mode"] = "link"
        print(f"   Added {pth} as an import place (link mode). Your library and database stay on this computer.\n")

def pick_folder(label, cur, hint="", must_exist=False):
    """Type a path, press Enter to keep the current one, or type B to browse."""
    while True:
        v = say_ask(label + "   (type B to browse)", cur, hint)
        if v.lower() == "b":
            v = browse(cur) or cur
        p = os.path.abspath(os.path.expanduser(v))
        if must_exist:                      # never create import folders by accident
            if os.path.isdir(p):
                n = sum(1 for f in os.listdir(p) if f.lower().endswith(MEDIA_EXT))
                print(f"   OK: {p}  ({n} media files directly inside)\n"); return p
            print(f"   That folder does not exist: {p}\n   Check the spelling or type B to browse.\n"); continue
        try:
            os.makedirs(p, exist_ok=True)
            t = os.path.join(p, ".w"); open(t, "w").close(); os.remove(t)
            return p
        except OSError as e:
            print(f"   Can't use that folder ({e}). Try another.\n"); cur = CFG_DEFAULTS["data_dir"]

def settings_wizard(cfg):
    print("\n=== Photogram setup (press Enter to keep the value in brackets) ===\n")
    cfg["data_dir"] = pick_folder("Where should uploaded files, thumbnails and the database be stored?", cfg["data_dir"],
        "Tip on Termux: keep this in your home folder, not /sdcard.")
    whole = False
    shared = os.path.expanduser("~/storage/shared")
    if os.path.isdir(shared):
        print("   Quick option: LINK ALL of this phone's internal storage (Downloads, Movies, Music, Pictures, DCIM...).")
        print("   Files stay where they are and use almost no extra space.")
        whole = input("   Do that? [y/N]: ").strip().lower().startswith("y"); print()
    if whole:
        cfg["import_dir"] = os.path.abspath(shared); cfg["import_mode"] = "link"
        cfg["group_series"] = "no"; cfg["photos"] = "no"
        print("   Import folder set to " + cfg["import_dir"] + " in link mode.\n")
    else:
        _imp = cfg["import_dir"] or os.path.join(cfg["data_dir"], "import")
        if _imp.startswith(cfg["data_dir"] + os.sep): os.makedirs(_imp, exist_ok=True)
        cfg["import_dir"] = pick_folder("Which folder do you usually import from?",
            _imp,
            "Used by Admin > Scan folder and the menu's import option. Subfolders become series.", must_exist=True)
    choose_drive(cfg)
    print("   Other places to import from (optional). Current extras: " + (", ".join(cfg["import_dirs"]) or "none"))
    print("   Type a folder path or B to browse. Type CLEAR to remove all extras. Press Enter when finished.\n")
    while True:
        v = input(f"   Add place [Enter = done]: ").strip()
        if not v: break
        if v.lower() == "clear": cfg["import_dirs"] = []; print("   Extras cleared."); continue
        if v.lower() == "b": v = browse(cfg["import_dir"]) or ""
        if not v: continue
        p = os.path.abspath(os.path.expanduser(v))
        if os.path.isdir(p) and p != cfg["import_dir"] and p not in cfg["import_dirs"]:
            cfg["import_dirs"].append(p); print(f"   Added {p}")
        else: print("   Not a folder, or already in the list.")
    print()
    if not whole:
        m = say_ask("Import mode: 'move' takes files into the library, 'link' leaves them where they are.", cfg["import_mode"]).lower()
        cfg["import_mode"] = "link" if m.startswith("l") else "move"
    g = say_ask("Turn each folder into a series? (yes/no)", cfg["group_series"]).lower()
    cfg["group_series"] = "no" if g.startswith("n") else "yes"
    p = say_ask("Import photos too? (yes/no). Thousands of photos make the library page slow.", cfg["photos"]).lower()
    cfg["photos"] = "no" if p.startswith("n") else "yes"
    cfg["port"] = say_ask("Port number?", cfg["port"])
    cfg["quota_gb"] = say_ask("Storage limit per user in GB? (0 = no limit; admin is never limited)", cfg["quota_gb"])
    cfg["max_file_gb"] = say_ask("Largest single file allowed, in GB?", cfg["max_file_gb"])
    cfg["invite"] = say_ask("Invite code new people must enter? (blank = automatic)", cfg["invite"])
    cfg["auto_scan_min"] = say_ask("Automatically check all import places for new files every how many minutes? (0 = never)", cfg["auto_scan_min"])
    cfg_save(cfg); print("   Settings saved.\n")
    return cfg

def configure():
    cfg, found = cfg_load()
    if INTERACTIVE and (not found or "--setup" in sys.argv):
        cfg = settings_wizard(cfg)
    for dm in cfg.get("drive_mounts") or []:
        if not os.path.ismount(dm) and not (os.name == "nt" and os.path.exists(dm)):
            print(f"Note: external drive {dm} is not connected. Its files will be unavailable until you plug it in.")
    os.environ["DATA_DIR"] = cfg["data_dir"]
    os.environ["IMPORT_DIR"] = cfg["import_dir"] or os.path.join(cfg["data_dir"], "import")
    os.environ["IMPORT_MODE"] = cfg["import_mode"]
    os.environ["PORT"] = str(cfg["port"])
    os.environ["DEFAULT_QUOTA_GB"] = str(cfg["quota_gb"])
    os.environ["MAX_FILE_GB"] = str(cfg["max_file_gb"])
    if cfg["invite"]: os.environ["INVITE_CODE"] = cfg["invite"]
    return cfg

if __name__ == "__main__":
    CFG = configure()
else:
    CFG, _ = cfg_load()

from flask import (Flask, Response, abort, g, jsonify, redirect, request,
                   send_from_directory, session)
from markupsafe import escape

BASE = HERE
DATA = os.path.abspath(os.environ.get("DATA_DIR") or BASE)
UPLOADS, TMP = os.path.join(DATA, "uploads"), os.path.join(DATA, "tmp_uploads")
LIBRARY = UPLOADS                          # kept as one folder: links and real files live together
THUMBS, CACHE = os.path.join(DATA, "thumbs"), os.path.join(DATA, "cache")
DB = os.path.join(DATA, "photogram.db")
HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "5000"))
MAX_FILE = int(float(os.environ.get("MAX_FILE_GB", "50")) * 1024**3)
DEFAULT_QUOTA_GB = float(os.environ.get("DEFAULT_QUOTA_GB", "0"))
IMPORT_DIR = os.path.abspath(os.environ.get("IMPORT_DIR") or os.path.join(DATA, "import"))
IMPORT_MODE = "link" if os.environ.get("IMPORT_MODE", "move").lower() == "link" else "move"
def all_places():
    """Default import folder first, then any saved extras."""
    out = []
    for d in [IMPORT_DIR] + list(CFG.get("import_dirs") or []):
        if d and d not in out: out.append(d)
    return out
GROUP_SERIES = str(CFG.get("group_series", "yes")).lower() != "no"
WITH_PHOTOS = str(CFG.get("photos", "yes")).lower() != "no"
IMG_EXT = (".jpg", ".jpeg", ".png", ".gif", ".webp")
PHOTO_FS = str(CFG.get("photo_fullscreen", "yes")).lower() != "no"      # tap a photo -> fills the screen
try: PHOTO_Q = max(30, min(95, int(CFG.get("photo_quality") or 80)))
except (TypeError, ValueError): PHOTO_Q = 80
try: PHOTO_MAX = int(CFG.get("photo_maxside") or 0)
except (TypeError, ValueError): PHOTO_MAX = 0
try: AUTO_SCAN_MIN = float(CFG.get("auto_scan_min") or 0)
except (TypeError, ValueError): AUTO_SCAN_MIN = 0.0
REQ_LIMIT = 40 * 1024 * 1024              # biggest single request (one chunk)
MAX_SESSIONS_PER_USER = 50
FFMPEG = shutil.which("ffmpeg")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("photogram")

for d in (DATA, UPLOADS, THUMBS, CACHE):
    os.makedirs(d, exist_ok=True)
if IMPORT_DIR.startswith(DATA + os.sep): os.makedirs(IMPORT_DIR, exist_ok=True)   # only auto-create inside our own data folder
def fpath(name):
    """Where a stored file really lives: the library folder first, then the internal uploads folder."""
    p = os.path.join(LIBRARY, name)
    return p if os.path.lexists(p) else os.path.join(UPLOADS, name)

shutil.rmtree(TMP, ignore_errors=True); os.makedirs(TMP)   # partial uploads die with the process

UP = {}                                   # active chunked uploads (in memory)
JOBS = {}                                 # MKV/MOV conversions: media id -> "working" | "failed"
JLOCK = threading.Lock()
CONVERT_SLOT = threading.Semaphore(1)     # one ffmpeg conversion at a time
NOTHUMB = set()
IMPORT = {"state": "idle", "done": 0, "skipped": 0, "msg": ""}; ILOCK = threading.Lock()

KIND = {**dict.fromkeys(["mp4", "mov", "webm", "mkv"], "video"),
        **dict.fromkeys(["mp3", "m4a", "wav", "ogg", "flac"], "audio"),
        **dict.fromkeys(["jpg", "png", "gif", "webp"], "image")}

def secret_file(name, make):
    p = os.path.join(DATA, name)
    if not os.path.exists(p):
        with open(p, "w") as f: f.write(make())
    try: os.chmod(p, 0o600)
    except OSError: pass
    with open(p) as f: return f.read().strip()

app = Flask(__name__)
app.config.update(MAX_CONTENT_LENGTH=REQ_LIMIT, SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  SESSION_COOKIE_SECURE=os.environ.get("SECURE_COOKIES") == "1",
                  PERMANENT_SESSION_LIFETIME=30 * 24 * 3600)
app.secret_key = os.environ.get("SECRET_KEY") or secret_file(".secret", lambda: secrets.token_hex(32))
INVITE = os.environ.get("INVITE_CODE") or secret_file(".invite", lambda: secrets.token_urlsafe(6))

# ---------- db ----------
def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB, timeout=10); g.db.row_factory = sqlite3.Row
    return g.db

@app.teardown_appcontext
def close_db(_):
    d = g.pop("db", None)
    if d: d.close()

def init_db():
    c = sqlite3.connect(DB, timeout=10)
    c.execute("PRAGMA journal_mode=WAL")
    c.executescript("""
    CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL COLLATE NOCASE,
      salt TEXT NOT NULL, pin_hash TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS media(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL,
      stored TEXT NOT NULL UNIQUE, orig TEXT NOT NULL, size INTEGER NOT NULL,
      kind TEXT NOT NULL, ext TEXT NOT NULL, created REAL NOT NULL, series TEXT);""")
    if "series" not in [r[1] for r in c.execute("PRAGMA table_info(media)")]:
        c.execute("ALTER TABLE media ADD COLUMN series TEXT")      # upgrade an older database in place
    ucols = [r[1] for r in c.execute("PRAGMA table_info(users)")]
    if "is_admin" not in ucols: c.execute("ALTER TABLE users ADD COLUMN is_admin INTEGER NOT NULL DEFAULT 0")
    if "quota_gb" not in ucols: c.execute("ALTER TABLE users ADD COLUMN quota_gb REAL")
    c.execute("CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, ts REAL NOT NULL, user_id INTEGER, "
              "user TEXT, ip TEXT, action TEXT NOT NULL, detail TEXT)")
    if not c.execute("SELECT 1 FROM users WHERE is_admin=1").fetchone():
        c.execute("UPDATE users SET is_admin=1 WHERE id=(SELECT MIN(id) FROM users)")
    c.executescript("""
    CREATE TABLE IF NOT EXISTS posts(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, caption TEXT NOT NULL DEFAULT '',
      created REAL NOT NULL, story_until REAL NOT NULL DEFAULT 0);
    CREATE TABLE IF NOT EXISTS post_media(post_id INTEGER NOT NULL, media_id INTEGER NOT NULL, pos INTEGER NOT NULL,
      owned INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(post_id, media_id));
    CREATE TABLE IF NOT EXISTS likes(post_id INTEGER NOT NULL, user_id INTEGER NOT NULL, PRIMARY KEY(post_id, user_id));
    CREATE TABLE IF NOT EXISTS comments(id INTEGER PRIMARY KEY, post_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
      text TEXT NOT NULL, created REAL NOT NULL);
    CREATE INDEX IF NOT EXISTS i_posts_created ON posts(created);
    CREATE INDEX IF NOT EXISTS i_comments_post ON comments(post_id);
    CREATE INDEX IF NOT EXISTS i_pm_media ON post_media(media_id);""")
    c.executescript("CREATE INDEX IF NOT EXISTS i_media_created ON media(created);"
                    "CREATE INDEX IF NOT EXISTS i_media_user_series ON media(user_id, series);")
    c.commit(); c.close()

# ---------- security ----------
def hash_pin(pin, salt):
    return "s1$" + hashlib.scrypt(pin.encode(), salt=salt.encode(), n=2**14, r=8, p=1, dklen=32).hex()

def check_pin(u, pin):
    if u["pin_hash"].startswith("s1$"):
        return hmac.compare_digest(u["pin_hash"], hash_pin(pin, u["salt"]))
    old = hashlib.sha256((u["salt"] + pin).encode()).hexdigest()     # legacy hash: verify, then upgrade
    if hmac.compare_digest(u["pin_hash"], old):
        db().execute("UPDATE users SET pin_hash=? WHERE id=?", (hash_pin(pin, u["salt"]), u["id"])); db().commit()
        return True
    return False

def sniff(h):
    """File type from its first bytes, never from the filename."""
    if h.startswith(b"\xff\xd8\xff"): return "jpg"
    if h.startswith(b"\x89PNG\r\n\x1a\n"): return "png"
    if h[:6] in (b"GIF87a", b"GIF89a"): return "gif"
    if h[:4] == b"RIFF":
        if h[8:12] == b"WEBP": return "webp"
        if h[8:12] == b"WAVE": return "wav"
    if h[4:8] == b"ftyp":
        b = h[8:12]
        if b in (b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1", b"avif", b"avis"):
            return None                                              # HEIF/AVIF stills are not MP4 video
        return "mov" if b == b"qt  " else "m4a" if b in (b"M4A ", b"M4B ") else "mp4"
    if h[:4] == b"\x1a\x45\xdf\xa3": return "webm" if b"webm" in h else "mkv"
    if h[:3] == b"ID3" or (len(h) > 1 and h[0] == 0xff and h[1] & 0xe0 == 0xe0): return "mp3"
    if h[:4] == b"OggS": return "ogg"
    if h[:4] == b"fLaC": return "flac"
    return None

_hits, _hlock = {}, threading.Lock()
def rate_limited(key, limit=8, window=60):
    now = time.time()
    with _hlock:
        if len(_hits) > 5000:                                        # keep memory bounded
            for k in [k for k, v in _hits.items() if not v or now - v[-1] > window]: _hits.pop(k, None)
        _hits[key] = [t for t in _hits.get(key, []) if now - t < window]
        if len(_hits[key]) >= limit: return True
        _hits[key].append(now); return False

def csrf_token():
    if "csrf" not in session: session["csrf"] = secrets.token_hex(16)
    return session["csrf"]

@app.before_request
def guard():
    if request.method == "POST":
        t = request.headers.get("X-CSRF") or request.form.get("csrf", "")
        if not hmac.compare_digest(t.encode(), session.get("csrf", "x").encode()): abort(403)

@app.after_request
def headers(r):
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["X-Frame-Options"] = "DENY"
    r.headers["Referrer-Policy"] = "same-origin"
    r.headers["Content-Security-Policy"] = ("default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; "
        "style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; "
        "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
    if request.path.startswith("/api/"): r.headers["Cache-Control"] = "no-store"
    return r

def wants_json(): return request.path.startswith(("/api/", "/media/", "/thumb/", "/cache/"))

@app.errorhandler(401)
def e401(_): return (jsonify(error="Sign in required."), 401) if wants_json() else redirect("/login")
@app.errorhandler(403)
def e403(_): return jsonify(error="Forbidden."), 403
@app.errorhandler(404)
def e404(_): return jsonify(error="Not found."), 404
@app.errorhandler(413)
def e413(_): return jsonify(error="Request too large."), 413
@app.errorhandler(500)
def e500(e):
    log.exception("Unhandled error: %s", e); return jsonify(error="Server error."), 500

@app.route("/healthz")
def healthz(): return "ok"

@app.route("/favicon.ico")
def favicon():
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="8" fill="#fdbd27"/>'
           '<path d="M12 9l12 7-12 7z" fill="#102343"/></svg>')
    return Response(svg, mimetype="image/svg+xml", headers={"Cache-Control": "max-age=86400"})

def client_ip():
    """Real visitor IP. Cloudflare's header is trusted only for requests from this
    machine (cloudflared), so LAN clients can't spoof it."""
    ra = request.remote_addr
    if ra in ("127.0.0.1", "::1"):
        return request.headers.get("CF-Connecting-IP") or ra
    return ra

def me(): return session.get("uid")
def need_login():
    if not me(): abort(401)
    u = db().execute("SELECT id, name, is_admin, quota_gb FROM users WHERE id=?", (me(),)).fetchone()
    if not u: session.clear(); abort(401)          # account was deleted
    g.user = u
def is_admin(): return bool(g.user["is_admin"])
def need_admin():
    need_login()
    if not is_admin(): abort(403)
def quota_bytes(u):
    if u["is_admin"]: return 0
    q = u["quota_gb"] if u["quota_gb"] is not None else DEFAULT_QUOTA_GB
    return int(q * 1024**3)                          # 0 = unlimited

def audit(action, detail="", uid=None, name=None):
    try:
        d = db()
        d.execute("INSERT INTO audit(ts,user_id,user,ip,action,detail) VALUES(?,?,?,?,?,?)",
                  (time.time(), uid or me(), name or session.get("name"), client_ip(), action, str(detail)[:300]))
        d.execute("DELETE FROM audit WHERE id <= (SELECT MAX(id) FROM audit) - 5000")
        d.commit()
    except Exception: log.exception("audit failed")

# ---------- maintenance ----------
def sweep():
    """Drop uploads abandoned for over 6 hours."""
    now = time.time()
    for k, s in list(UP.items()):
        try: idle = now - os.path.getmtime(s["path"])
        except OSError: idle = 1e9
        if idle > 6 * 3600:
            UP.pop(k, None)
            try: os.remove(s["path"])
            except OSError: pass

def sweeper():
    while True:
        time.sleep(600)
        try: sweep()
        except Exception: log.exception("sweep failed")

def purge(stored):
    stem = stored.rsplit(".", 1)[0]
    for p in (os.path.join(UPLOADS, stored), os.path.join(LIBRARY, stored), os.path.join(THUMBS, stem + ".jpg"), os.path.join(CACHE, stem + ".mp4"), os.path.join(DATA, "previews", stem + ".jpg")):
        try: os.remove(p)
        except OSError: pass
    NOTHUMB.discard(stem)

def make_thumb(name, kind):
    stem = name.rsplit(".", 1)[0]; src = fpath(name); dst = os.path.join(THUMBS, stem + ".jpg")
    try:
        if kind == "image":
            from PIL import Image
            with Image.open(src) as im:
                im.thumbnail((240, 240)); im.convert("RGB").save(dst, "JPEG", quality=75)
        elif kind == "video" and FFMPEG:
            for ss in ("3", "0"):
                subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-ss", ss, "-i", src, "-frames:v", "1",
                                "-vf", "scale=240:-2", dst], timeout=60, capture_output=True)
                if os.path.exists(dst): break
    except Exception: pass
    if not os.path.exists(dst): NOTHUMB.add(stem)

# ---------- pages ----------
@app.route("/")
def index():
    need_login()
    nav = "<a data-v=adm><i>&#9881;</i>Admin</a>" if is_admin() else ""
    return (web_file("page.html").replace("__ADMINNAV__", nav).replace("__CSRF__", csrf_token()).replace("__ISADM__", "true" if is_admin() else "false")
                .replace("__NAME__", str(escape(session["name"]))).replace("__INIT__", str(escape(session["name"][:1].upper()))))

@app.route("/login", methods=["GET", "POST"])
def login():
    err = ""
    if request.method == "POST":
        name = request.form.get("name", "").strip()[:24]
        pin = request.form.get("pin", "")
        if rate_limited("ip:" + str(client_ip())) or rate_limited("n:" + name.lower(), limit=10):
            err = "Too many attempts. Wait a minute."
        elif not name or not (pin.isdigit() and 4 <= len(pin) <= 8):
            err = "Name required. PIN must be 4-8 digits."
        else:
            u = db().execute("SELECT * FROM users WHERE name=?", (name,)).fetchone()
            if u is None:
                if not hmac.compare_digest(request.form.get("invite", "").strip().encode(), INVITE.encode()):
                    err = "New accounts need a valid invite code."; audit("signup_denied", name, name=name)
                else:
                    salt = secrets.token_hex(8)
                    try:
                        first = db().execute("SELECT 1 FROM users WHERE is_admin=1").fetchone() is None
                        cur = db().execute("INSERT INTO users(name,salt,pin_hash,is_admin) VALUES(?,?,?,?)",
                                           (name, salt, hash_pin(pin, salt), int(first)))
                        db().commit()
                    except sqlite3.IntegrityError:
                        err = "That name was just taken. Try again."
                    else:
                        session.clear(); session.permanent = True
                        session["uid"] = cur.lastrowid; session["name"] = name
                        log.info("new user %s", name); audit("signup", uid=cur.lastrowid, name=name); return redirect("/")
            elif check_pin(u, pin):
                session.clear(); session.permanent = True
                session["uid"] = u["id"]; session["name"] = u["name"]
                audit("login"); return redirect("/")
            else:
                err = "Wrong PIN."; log.warning("failed login for %s from %s", name, client_ip()); audit("login_failed", uid=u["id"], name=u["name"])
    box = f'<div class=err>{escape(err)}</div>' if err else ""
    return web_file("login.html").replace("__ERR__", box).replace("__CSRF__", csrf_token())

@app.route("/logout", methods=["POST"])
def logout():
    session.clear(); return redirect("/login")

# ---------- library ----------
@app.route("/api/media")
def media():
    need_login()
    rows = db().execute("""SELECT m.id, m.user_id, m.orig, m.size, m.kind, m.ext, m.created, m.stored, m.series,
        u.name AS owner, m.user_id=? AS mine FROM media m JOIN users u ON u.id=m.user_id
        ORDER BY m.created DESC""", (me(),)).fetchall()
    return jsonify([{**dict(r), "mine": bool(r["mine"]) or is_admin()} for r in rows])

@app.route("/api/stats")
def stats():
    need_login()
    used = db().execute("SELECT COALESCE(SUM(size),0) FROM media").fetchone()[0]
    mine = db().execute("SELECT COALESCE(SUM(size),0) FROM media WHERE user_id=?", (me(),)).fetchone()[0]
    return jsonify(used=used, free=shutil.disk_usage(LIBRARY).free, ffmpeg=bool(FFMPEG), mine=mine, quota=quota_bytes(g.user), photo_fs=PHOTO_FS)

@app.route("/media/<name>")
def get_media(name):
    need_login()
    r = db().execute("SELECT orig FROM media WHERE stored=?", (name,)).fetchone()
    if not r: abort(404)
    dl = request.args.get("dl") == "1"   # Range requests supported -> seeking works
    return send_from_directory(os.path.dirname(fpath(name)), name, as_attachment=dl, download_name=r["orig"])

@app.route("/thumb/<name>")
def thumb(name):
    need_login()
    stem = name.rsplit(".", 1)[0]
    if not re.fullmatch(r"[0-9a-f]{32}", stem) or stem in NOTHUMB: abort(404)
    if not os.path.exists(os.path.join(THUMBS, stem + ".jpg")):
        r = db().execute("SELECT stored, kind FROM media WHERE stored LIKE ?", (stem + ".%",)).fetchone()
        if not r or r["kind"] == "audio": abort(404)
        make_thumb(r["stored"], r["kind"])                           # backfills older uploads on demand
    return send_from_directory(THUMBS, stem + ".jpg", max_age=86400)

@app.route("/cache/<name>")
def cached(name):
    need_login()
    if not re.fullmatch(r"[0-9a-f]{32}\.mp4", name): abort(404)
    return send_from_directory(CACHE, name)

@app.route("/api/delete/<int:mid>", methods=["POST"])
def delete(mid):
    need_login()
    r = db().execute("SELECT stored, orig, user_id FROM media WHERE id=?", (mid,)).fetchone()
    if not r or (r["user_id"] != me() and not is_admin()): abort(403)
    db().execute("DELETE FROM media WHERE id=?", (mid,)); db().commit()
    purge(r["stored"])
    audit("delete", f'{r["orig"]} (owner id {r["user_id"]})')
    return jsonify(ok=True)

@app.route("/api/delete_series", methods=["POST"])
def delete_series():
    need_login()
    name = request.form.get("name", "")
    uid = request.form.get("uid", type=int) if is_admin() else None
    uid = uid or me()
    rows = db().execute("SELECT id, stored FROM media WHERE series=? AND user_id=?", (name, uid)).fetchall()
    db().execute("DELETE FROM media WHERE series=? AND user_id=?", (name, uid)); db().commit()
    for r in rows: purge(r["stored"])
    audit("delete_series", f"{name} ({len(rows)} files, owner id {uid})")
    return jsonify(ok=True, n=len(rows))

# ---------- MKV/MOV -> MP4 (stream copy, cached, runs in the background) ----------
def remux_job(mid, src, out):
    tmp = out + ".part.mp4"
    try:
        with CONVERT_SLOT:
            for ac in ("copy", "aac"):          # keep the audio if the browser can play it, else re-encode just audio
                p = subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-i", src, "-map", "0:v:0", "-map", "0:a:0?",
                                    "-c:v", "copy", "-c:a", ac, "-movflags", "+faststart", tmp],
                                   capture_output=True, timeout=4 * 3600)
                if p.returncode == 0:
                    os.replace(tmp, out)
                    with JLOCK: JOBS.pop(mid, None)
                    return
        raise RuntimeError("ffmpeg failed")
    except Exception as e:
        log.warning("remux %s failed: %s", mid, e)
        with JLOCK: JOBS[mid] = "failed"
        try: os.remove(tmp)
        except OSError: pass

@app.route("/api/remux/<int:mid>", methods=["POST"])
def remux(mid):
    need_login()
    r = db().execute("SELECT stored FROM media WHERE id=?", (mid,)).fetchone()
    if not r or not FFMPEG: abort(404)
    stem = r["stored"].rsplit(".", 1)[0]; out = os.path.join(CACHE, stem + ".mp4")
    if os.path.exists(out): return jsonify(state="ready", url="/cache/" + stem + ".mp4")
    with JLOCK:
        st = JOBS.get(mid)
        if st == "failed": JOBS.pop(mid); return jsonify(state="failed")
        if st is None:
            JOBS[mid] = "working"
            threading.Thread(target=remux_job, args=(mid, fpath(r["stored"]), out), daemon=True).start()
    return jsonify(state="working")

# ---------- chunked upload (parallel-safe, retry-safe, resumable) ----------
@app.route("/api/upload/start", methods=["POST"])
def up_start():
    need_login()
    size = request.form.get("size", 0, type=int)
    if size <= 0 or size > MAX_FILE: return jsonify(error="Invalid file size."), 400
    q = quota_bytes(g.user)
    if q:
        used = db().execute("SELECT COALESCE(SUM(size),0) FROM media WHERE user_id=?", (me(),)).fetchone()[0]
        pend = sum(x["size"] for x in UP.values() if x["user"] == me())
        if used + pend + size > q: return jsonify(error="Storage quota exceeded."), 403
    if sum(1 for s in UP.values() if s["user"] == me()) >= MAX_SESSIONS_PER_USER:
        return jsonify(error="Too many unfinished uploads. Try again later."), 429
    if shutil.disk_usage(DATA).free < size + 2 * 1024**3 or shutil.disk_usage(LIBRARY).free < size + 256 * 1024**2:
        return jsonify(error="Not enough free disk space on the server."), 507
    sweep()
    uid = uuid.uuid4().hex; path = os.path.join(TMP, uid); open(path, "wb").close()
    UP[uid] = {"user": me(), "size": size, "path": path, "lock": threading.Lock(),
               "got": {}, "orig": request.form.get("orig", "file").replace("\\", "/").strip("/").replace("/", " - ")[:200] or "file",
               "series": request.form.get("series", "").strip().replace("/", " ")[:120] or None}
    return jsonify(id=uid)

def sess(uid):
    s = UP.get(uid)
    if not s or s["user"] != me(): abort(404)
    return s

@app.route("/api/upload/chunk/<uid>", methods=["POST"])
def up_chunk(uid):
    need_login(); s = sess(uid)
    off = request.args.get("offset", -1, type=int)
    n = request.content_length or 0
    if off < 0 or n <= 0 or off + n > s["size"]:
        return jsonify(error="Bad chunk."), 400
    left = n                              # stream straight to disk at its own offset:
    with open(s["path"], "r+b") as f:     # no RAM buffer, order doesn't matter, a re-sent chunk overwrites itself
        f.seek(off)
        while left:
            b = request.stream.read(min(left, 1 << 20))
            if not b: break
            f.write(b); left -= len(b)
    if left: return jsonify(error="Short chunk."), 400
    with s["lock"]: s["got"][off] = n
    return jsonify(ok=True)

@app.route("/api/upload/status/<uid>")
def up_status(uid):
    need_login(); s = sess(uid)
    return jsonify(got=[[o, n] for o, n in s["got"].items()])

def complete(got, size):
    pos = 0
    for o in sorted(got):
        if o != pos: return False         # gap or overlap
        pos += got[o]
    return pos == size

@app.route("/api/upload/finish/<uid>", methods=["POST"])
def up_finish(uid):
    need_login(); s = sess(uid)
    if not complete(s["got"], s["size"]):
        return jsonify(error="Upload incomplete."), 400
    with open(s["path"], "rb") as f: ext = sniff(f.read(64))
    if ext not in KIND:
        os.remove(s["path"]); UP.pop(uid, None)
        return jsonify(error="Unsupported type (HEIC/AVIF photos are not supported). Use MP4, MOV, WEBM, MKV, MP3, M4A, WAV, OGG, FLAC, JPG, PNG, GIF or WEBP."), 400
    name = f"{uuid.uuid4().hex}.{ext}"; dest = os.path.join(LIBRARY, name)
    shutil.move(s["path"], dest); UP.pop(uid, None)
    try:
        cur = db().execute("INSERT INTO media(user_id,stored,orig,size,kind,ext,created,series) VALUES(?,?,?,?,?,?,?,?)",
                           (me(), name, s["orig"], s["size"], KIND[ext], ext, time.time(), s["series"]))
        mid = cur.lastrowid; db().commit()
    except sqlite3.Error:
        log.exception("db insert failed"); os.remove(dest)
        return jsonify(error="Database error."), 500
    audit("upload", f'{s["orig"]} ({s["size"]} bytes) -> {name}')
    threading.Thread(target=make_thumb, args=(name, KIND[ext]), daemon=True).start()
    return jsonify(ok=True, id=mid, stored=name)

# ---------- admin ----------
@app.route("/api/admin/users")
def adm_users():
    need_admin()
    rows = db().execute("""SELECT u.id, u.name, u.is_admin, u.quota_gb, COUNT(m.id) AS n,
        COALESCE(SUM(m.size),0) AS used FROM users u LEFT JOIN media m ON m.user_id=u.id
        GROUP BY u.id ORDER BY u.id""").fetchall()
    return jsonify(users=[dict(r) for r in rows], default_quota=DEFAULT_QUOTA_GB, invite=INVITE,
                   import_dir=IMPORT_DIR, import_mode=IMPORT_MODE, places=all_places(), auto=AUTO_SCAN_MIN,
                   group=GROUP_SERIES, photos=WITH_PHOTOS, photo_fs=PHOTO_FS, photo_q=PHOTO_Q, photo_max=PHOTO_MAX)

def dir_size(p):
    n = 0
    for root, _, files in os.walk(p):
        for f in files:
            try: n += os.lstat(os.path.join(root, f)).st_size
            except OSError: pass
    return n

@app.route("/api/admin/storage")
def adm_storage():
    need_admin()
    du = shutil.disk_usage(DATA)
    real = linked = 0
    for base in dict.fromkeys([UPLOADS, LIBRARY]):
        for f in os.listdir(base):
            p = os.path.join(base, f)
            try:
                if os.path.islink(p): linked += os.path.getsize(p) if os.path.exists(p) else 0
                else: real += os.lstat(p).st_size
            except OSError: pass
    lib = None
    if LIBRARY != UPLOADS:
        try: lib = shutil.disk_usage(LIBRARY)
        except OSError: pass
    kinds = db().execute("SELECT kind, COUNT(*) AS n, COALESCE(SUM(size),0) AS s FROM media GROUP BY kind").fetchall()
    top = db().execute("""SELECT m.orig, m.size, m.stored, u.name AS owner FROM media m
        JOIN users u ON u.id=m.user_id ORDER BY m.size DESC LIMIT 10""").fetchall()
    top = [{"orig": r["orig"], "size": r["size"], "owner": r["owner"],
            "linked": os.path.islink(os.path.join(UPLOADS, r["stored"]))} for r in top]
    return jsonify(total=du.total, used=du.used, free=du.free, uploads=real, linked=linked,
                   lib_dir=LIBRARY if lib else None, lib_total=lib.total if lib else 0, lib_used=lib.used if lib else 0, lib_free=lib.free if lib else 0,
                   thumbs=dir_size(THUMBS), cache=dir_size(CACHE), tmp=dir_size(TMP),
                   kinds=[dict(r) for r in kinds], top=top)

@app.route("/api/admin/clear_cache", methods=["POST"])
def adm_clear_cache():
    """Delete converted MKV/MOV copies. They are rebuilt the next time someone plays the video."""
    need_admin(); n = freed = 0
    for f in os.listdir(CACHE):
        if f.endswith(".mp4") and not f.endswith(".part.mp4"):
            p = os.path.join(CACHE, f)
            try: freed += os.path.getsize(p); os.remove(p); n += 1
            except OSError: pass
    audit("clear_cache", f"{n} files, {freed} bytes")
    return jsonify(ok=True, n=n, freed=freed)

@app.route("/api/admin/log")
def adm_log():
    need_admin()
    rows = db().execute("SELECT ts, user, ip, action, detail FROM audit ORDER BY id DESC LIMIT 200").fetchall()
    return jsonify([dict(r) for r in rows])

@app.route("/api/admin/quota", methods=["POST"])
def adm_quota():
    need_admin()
    uid = request.form.get("uid", type=int); raw = request.form.get("gb", "").strip()
    try: val = None if raw == "" else float(raw)
    except ValueError: return jsonify(error="Enter a number."), 400
    if val is not None and val < 0: return jsonify(error="Must be 0 or more."), 400
    db().execute("UPDATE users SET quota_gb=? WHERE id=?", (val, uid)); db().commit()
    audit("set_quota", f"user id {uid} -> {raw or 'default'} GB")
    return jsonify(ok=True)

@app.route("/api/admin/reset_pin", methods=["POST"])
def adm_reset_pin():
    need_admin()
    uid = request.form.get("uid", type=int); pin = request.form.get("pin", "").strip()
    if not (pin.isdigit() and 4 <= len(pin) <= 8): return jsonify(error="PIN must be 4-8 digits."), 400
    u = db().execute("SELECT name FROM users WHERE id=?", (uid,)).fetchone()
    if not u: abort(404)
    salt = secrets.token_hex(8)
    db().execute("UPDATE users SET salt=?, pin_hash=? WHERE id=?", (salt, hash_pin(pin, salt), uid)); db().commit()
    audit("reset_pin", f'{u["name"]} (id {uid})')
    return jsonify(ok=True)
@app.route("/api/admin/delete_user", methods=["POST"])
def adm_del_user():
    need_admin()
    uid = request.form.get("uid", type=int)
    if uid == me(): return jsonify(error="You cannot delete yourself."), 400
    u = db().execute("SELECT name FROM users WHERE id=?", (uid,)).fetchone()
    if not u: abort(404)
    rows = db().execute("SELECT stored FROM media WHERE user_id=?", (uid,)).fetchall()
    drop_posts("user_id=?", (uid,))
    for t in ("likes", "comments"): db().execute(f"DELETE FROM {t} WHERE user_id=?", (uid,))
    db().execute("DELETE FROM media WHERE user_id=?", (uid,)); db().execute("DELETE FROM users WHERE id=?", (uid,)); db().commit()
    for r in rows: purge(r["stored"])
    for k, x in list(UP.items()):
        if x["user"] == uid:
            UP.pop(k, None)
            try: os.remove(x["path"])
            except OSError: pass
    audit("delete_user", f'{u["name"]} (id {uid}, {len(rows)} files)')
    return jsonify(ok=True)

# ---------- import files from any folder on the server ----------
def count_media(folder):
    n = 0
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        n += sum(1 for f in files if f.lower().endswith(MEDIA_EXT) and not f.startswith("."))
    return n

def import_job(uid, uname, ip, src_dir, mode, series_name=None, echo=False, base=0):
    """Import one folder. First subfolder = series; loose files get series_name if given. Returns (done, skipped, msg)."""
    done = skipped = 0; msg = ""
    try:
        c = sqlite3.connect(DB, timeout=10)
        linked = set()
        if mode == "link":
            for f in os.listdir(UPLOADS):
                p = os.path.join(UPLOADS, f)
                if os.path.islink(p): linked.add(os.path.realpath(p))
        for root, dirs, files in os.walk(src_dir):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            rel = os.path.relpath(root, src_dir)
            parts = [] if rel == "." else rel.split(os.sep)
            if GROUP_SERIES:
                series = parts[0][:120] if parts else (series_name[:120] if series_name else None)
                sub = " - ".join(parts[1:])                                # deeper folders (Season 1) stay in the name
            else:
                series = series_name[:120] if series_name else None; sub = ""   # flat: listed by type (Video / Music / Photos)
            for fn in sorted(files):
                src = os.path.join(root, fn); dest = None
                try:
                    low = fn.lower()
                    if not low.endswith(MEDIA_EXT): continue                     # not media by name: ignore quickly
                    if not WITH_PHOTOS and low.endswith(IMG_EXT): continue
                    if fn.startswith(".") or time.time() - os.path.getmtime(src) < 10:
                        skipped += 1; continue                               # hidden, or still being copied in
                    real = os.path.realpath(src)
                    if mode == "link" and real in linked: continue           # already imported
                    with open(src, "rb") as f: ext = sniff(f.read(64))
                    if ext not in KIND: skipped += 1; continue
                    size = os.path.getsize(src)
                    name = f"{uuid.uuid4().hex}.{ext}"; dest = os.path.join(UPLOADS if mode == "link" else LIBRARY, name)
                    if mode == "link": os.symlink(real, dest); linked.add(real)
                    else: shutil.move(src, dest)
                    c.execute("INSERT INTO media(user_id,stored,orig,size,kind,ext,created,series) VALUES(?,?,?,?,?,?,?,?)",
                              (uid, name, ((sub + " - " if sub else "") + fn)[:200], size, KIND[ext], ext, time.time(), series)); c.commit()
                    done += 1; IMPORT["done"] = base + done
                    if echo: print(f"   [{base + done}] {fn}")
                except Exception:
                    log.exception("import failed for %s", src); skipped += 1
                    if dest and os.path.lexists(dest) and not os.path.exists(src):
                        pass                                                 # moved but DB failed: keep the file
                    elif dest and os.path.lexists(dest):
                        try: os.remove(dest)
                        except OSError: pass
        if mode == "move":                                                   # tidy empty folders left behind
            for root, dirs, files in os.walk(src_dir, topdown=False):
                if root != src_dir and not os.listdir(root):
                    try: os.rmdir(root)
                    except OSError: pass
        c.execute("INSERT INTO audit(ts,user_id,user,ip,action,detail) VALUES(?,?,?,?,?,?)",
                  (time.time(), uid, uname, ip, "import", f"{done} added, {skipped} skipped ({mode}) from {src_dir}"[:300])); c.commit(); c.close()
    except Exception as e:
        log.exception("import crashed"); msg = "error: " + str(e)[:80]
    return done, skipped, msg

def run_import(uid, uname, ip, dirs, mode=None, series_name=None, echo=False):
    """Import several folders one after another and publish the combined result in IMPORT."""
    mode = mode or IMPORT_MODE; tot_d = tot_s = 0; msgs = []
    try:
        for d in dirs:
            if not os.path.isdir(d): msgs.append("missing: " + d); continue
            if mode == "move" and os.path.realpath(d) in ("/storage/emulated/0", "/sdcard"):
                msgs.append("move mode refused for whole storage; use link"); continue
            dm_ = "link" if on_external(d) else mode                      # never move files off an external drive
            dn, sk, m = import_job(uid, uname, ip, d, dm_, series_name, echo, tot_d)
            tot_d += dn; tot_s += sk
            if m: msgs.append(m)
    finally:
        with ILOCK: IMPORT.update(state="idle", done=tot_d, skipped=tot_s, msg="; ".join(msgs)[:160])

def auto_scanner():
    """Optional: every N minutes, import new files from all saved places."""
    while True:
        time.sleep(max(60, AUTO_SCAN_MIN * 60))
        try:
            c = sqlite3.connect(DB, timeout=10)
            adm = c.execute("SELECT id, name FROM users WHERE is_admin=1 ORDER BY id LIMIT 1").fetchone(); c.close()
            if not adm: continue
            with ILOCK:
                if IMPORT["state"] == "running": continue
                IMPORT.update(state="running", done=0, skipped=0, msg="")
            run_import(adm[0], adm[1], "auto", [d for d in all_places() if os.path.isdir(d)], IMPORT_MODE)
            if IMPORT["done"]: log.info("auto-scan added %s file(s)", IMPORT["done"])
        except Exception: log.exception("auto-scan failed")

@app.route("/api/admin/import", methods=["POST"])
def adm_import():
    need_admin()
    raw = request.form.get("path", "").strip()
    mode = request.form.get("mode", "").strip().lower()
    mode = mode if mode in ("move", "link") else IMPORT_MODE
    sname = request.form.get("series", "").strip() or None
    if raw == "__all__": dirs = [d for d in all_places() if os.path.isdir(d)]
    elif raw:
        p = os.path.abspath(os.path.expanduser(raw))
        if not os.path.isdir(p): return jsonify(error="That folder does not exist on the server."), 400
        dirs = [p]
    else: dirs = [IMPORT_DIR]
    if not dirs: return jsonify(error="No folders to scan."), 400
    with ILOCK:
        if IMPORT["state"] != "running":
            IMPORT.update(state="running", done=0, skipped=0, msg="")
            threading.Thread(target=run_import, args=(me(), session.get("name"), client_ip(), dirs, mode, sname), daemon=True).start()
        return jsonify(dict(IMPORT))

@app.route("/api/admin/prune", methods=["POST"])
def adm_prune():
    """Find library entries whose file is gone (deleted or moved on the phone). go=1 removes them."""
    need_admin()
    rows = db().execute("SELECT id, stored FROM media").fetchall()
    off = [m for m in (CFG.get("drive_mounts") or []) if not os.path.ismount(m)]
    def _offline(name):                                   # linked file whose drive is simply unplugged
        try: t = os.readlink(fpath(name))
        except OSError: return False
        return any(t.startswith(m.rstrip("/\\") + os.sep) for m in off)
    gone = [r for r in rows if not os.path.exists(fpath(r["stored"])) and not _offline(r["stored"])]
    if request.form.get("go") == "1":
        for r in gone:
            db().execute("DELETE FROM media WHERE id=?", (r["id"],)); purge(r["stored"])
        db().commit(); audit("prune", f"{len(gone)} entries removed")
        return jsonify(ok=True, removed=len(gone))
    return jsonify(missing=len(gone))

# ---------- admin: photo settings + recompress ----------
RECOMP = {"state": "idle", "done": 0, "total": 0, "changed": 0, "saved": 0, "dry": False, "msg": ""}
RLOCK = threading.Lock()

def recompress_job(quality, maxside, dry, uid, uname, ip):
    """Rewrite JPEG/WEBP files that live in the library at a lower quality. Linked files are never touched."""
    c = None
    try:
        from PIL import Image, ImageOps
        c = sqlite3.connect(DB, timeout=30)
        rows = c.execute("SELECT id, stored FROM media WHERE kind='image'").fetchall()
        rows = [r for r in rows if r[1].lower().endswith((".jpg", ".jpeg", ".webp"))]
        RECOMP["total"] = len(rows)
        for mid, stored in rows:
            RECOMP["done"] += 1
            p = os.path.join(UPLOADS, stored); tmp = p + ".recomp"
            try:
                if os.path.islink(p) or not os.path.isfile(p): continue
                old = os.path.getsize(p)
                with Image.open(p) as im0:
                    fmt = im0.format
                    if fmt not in ("JPEG", "WEBP") or getattr(im0, "is_animated", False): continue
                    icc = im0.info.get("icc_profile")
                    im = ImageOps.exif_transpose(im0)          # bake in the rotation, then drop metadata
                    if maxside and max(im.size) > maxside: im.thumbnail((maxside, maxside), Image.LANCZOS)
                    if fmt == "JPEG":
                        kw = {"icc_profile": icc} if icc else {}
                        im.convert("RGB").save(tmp, "JPEG", quality=quality, optimize=True, progressive=True, **kw)
                    else:
                        im.save(tmp, "WEBP", quality=quality)
                new = os.path.getsize(tmp)
                if new < old * 0.97:                           # only keep it if it is really smaller
                    RECOMP["changed"] += 1; RECOMP["saved"] += old - new
                    if not dry:
                        os.replace(tmp, p)
                        c.execute("UPDATE media SET size=? WHERE id=?", (new, mid)); c.commit()
                if os.path.exists(tmp): os.remove(tmp)
            except Exception:
                log.exception("recompress failed for %s", stored)
                try: os.remove(tmp)
                except OSError: pass
        if not dry:
            c.execute("INSERT INTO audit(ts,user_id,user,ip,action,detail) VALUES(?,?,?,?,?,?)",
                      (time.time(), uid, uname, ip, "recompress",
                       f"q{quality} max{maxside}: {RECOMP['changed']} photos, {RECOMP['saved']} bytes saved"))
            c.commit()
        RECOMP["state"] = "done"
    except ImportError:
        RECOMP.update(state="error", msg="Pillow is not installed. Run: pip install pillow")
    except Exception as e:
        log.exception("recompress crashed"); RECOMP.update(state="error", msg=str(e)[:200])
    finally:
        if c: c.close()

def _photo_form():
    try:
        q = max(30, min(95, int(request.form.get("quality", PHOTO_Q))))
        mx = int(request.form.get("maxside", PHOTO_MAX))
    except ValueError: return None
    return q, (mx if mx in (0, 1280, 1920, 2560, 3840) else 0)

@app.route("/api/admin/photo_settings", methods=["POST"])
def adm_photo_settings():
    global WITH_PHOTOS, PHOTO_FS, PHOTO_Q, PHOTO_MAX
    need_admin()
    v = _photo_form()
    if not v: return jsonify(error="Bad value."), 400
    PHOTO_Q, PHOTO_MAX = v
    WITH_PHOTOS = request.form.get("photos", "1") == "1"
    PHOTO_FS = request.form.get("fullscreen", "1") == "1"
    CFG.update(photos="yes" if WITH_PHOTOS else "no", photo_fullscreen="yes" if PHOTO_FS else "no",
               photo_quality=str(PHOTO_Q), photo_maxside=str(PHOTO_MAX))
    try: cfg_save(CFG)
    except OSError: return jsonify(error="Applied now, but could not write the config file."), 500
    audit("photo_settings", f"photos={WITH_PHOTOS} fullscreen={PHOTO_FS} q={PHOTO_Q} max={PHOTO_MAX}")
    return jsonify(ok=True)

@app.route("/api/admin/recompress", methods=["POST"])
def adm_recompress():
    need_admin()
    v = _photo_form()
    if not v: return jsonify(error="Bad value."), 400
    dry = request.form.get("dry") == "1"
    with RLOCK:
        if RECOMP["state"] == "running": return jsonify(dict(RECOMP))
        RECOMP.update(state="running", done=0, total=0, changed=0, saved=0, dry=dry, msg="")
    threading.Thread(target=recompress_job, args=(v[0], v[1], dry, me(), session.get("name"), client_ip()), daemon=True).start()
    return jsonify(dict(RECOMP))

@app.route("/api/admin/recompress/status")
def adm_recompress_status():
    need_admin(); return jsonify(dict(RECOMP))

@app.route("/api/admin/place_add", methods=["POST"])
def adm_place_add():
    need_admin()
    p = os.path.abspath(os.path.expanduser(request.form.get("path", "").strip()))
    if not os.path.isdir(p): return jsonify(error="That folder does not exist on the server."), 400
    if p not in all_places():
        CFG["import_dirs"] = list(CFG.get("import_dirs") or []) + [p]; cfg_save(CFG)
    return jsonify(ok=True, places=all_places())

@app.route("/api/admin/place_remove", methods=["POST"])
def adm_place_remove():
    need_admin()
    p = request.form.get("path", "").strip()
    if p == IMPORT_DIR: return jsonify(error="That is the default folder. Change it with: python server2.py --setup"), 400
    CFG["import_dirs"] = [d for d in (CFG.get("import_dirs") or []) if d != p]; cfg_save(CFG)
    return jsonify(ok=True, places=all_places())

@app.route("/api/admin/browse")
def adm_browse():
    need_admin()
    p = os.path.abspath(os.path.expanduser(request.args.get("path", "").strip() or IMPORT_DIR))
    if not os.path.isdir(p): p = DATA
    try: names = os.listdir(p)
    except OSError: return jsonify(error="Can't open that folder."), 400
    dirs = sorted(d for d in names if not d.startswith(".") and os.path.isdir(os.path.join(p, d)))
    n = sum(1 for f in names if f.lower().endswith(MEDIA_EXT) and os.path.isfile(os.path.join(p, f)))
    return jsonify(path=p, parent=os.path.dirname(p) if p != "/" else None, dirs=dirs, media=n)

@app.route("/api/admin/import/status")
def adm_import_status():
    need_admin(); return jsonify(dict(IMPORT))

# ---------- speed test ----------
BLOCK = os.urandom(1024 * 1024)

@app.route("/api/speedtest/down")
def st_down():
    need_login()
    mb = max(1, min(request.args.get("mb", 16, type=int), 256))
    return Response((BLOCK for _ in range(mb)), mimetype="application/octet-stream",
                    headers={"Content-Length": str(mb * 1024 * 1024), "Cache-Control": "no-store"})

@app.route("/api/speedtest/up", methods=["POST"])
def st_up():
    need_login(); n = 0
    while True:
        b = request.stream.read(1 << 20)
        if not b: break
        n += len(b)
    return jsonify(bytes=n)

@app.route("/api/speedtest/disk", methods=["POST"])
def st_disk():
    need_login()
    p = os.path.join(TMP, "disk_" + secrets.token_hex(4)); t = time.time()
    with open(p, "wb") as f:
        for _ in range(64): f.write(BLOCK)
        f.flush(); os.fsync(f.fileno())
    dt = max(time.time() - t, 1e-6); os.remove(p)
    return jsonify(mbps=64 / dt)

# ---------- web files (HTML / CSS / JS live in the web/ folder next to this file) ----------
WEB = os.path.join(HERE, "web")
ASSETS = ("base.css", "login.css", "page.css", "app.js")

def web_file(name):
    with open(os.path.join(WEB, name), encoding="utf-8") as f: return f.read()   # re-read each time: edit and refresh, no restart

@app.route("/assets/<name>")
def assets(name):
    if name not in ASSETS: abort(404)
    r = send_from_directory(WEB, name, max_age=0)
    r.headers["Cache-Control"] = "no-cache"
    return r


# ---------- feed: posts, likes, comments, stories ----------
STORY_HOURS = float(CFG.get("story_hours") or 48)        # how long an admin's newest post stays in the stories bar
FEED_PAGE = 8
PREV = os.path.join(DATA, "previews")

def feed_rows(where="", args=(), limit=FEED_PAGE):
    """Posts newest first, with their media, like and comment counts. Returns (posts, last_id, fetched)."""
    d = db()
    rows = d.execute(f"""SELECT p.id, p.user_id, p.caption, p.created, p.story_until, u.name AS owner, u.is_admin AS oadm
        FROM posts p JOIN users u ON u.id=p.user_id {where} ORDER BY p.id DESC LIMIT ?""", (*args, limit)).fetchall()
    if not rows: return [], 0, 0
    ids = [r["id"] for r in rows]; qm = ",".join("?" * len(ids))
    media = {}
    for r in d.execute(f"""SELECT pm.post_id, m.id, m.stored, m.orig, m.kind, m.ext, m.size FROM post_media pm
        JOIN media m ON m.id=pm.media_id WHERE pm.post_id IN ({qm}) ORDER BY pm.pos""", ids):
        media.setdefault(r["post_id"], []).append({k: r[k] for k in ("id", "stored", "orig", "kind", "ext", "size")})
    lc = {r[0]: r[1] for r in d.execute(f"SELECT post_id, COUNT(*) FROM likes WHERE post_id IN ({qm}) GROUP BY post_id", ids)}
    cc = {r[0]: r[1] for r in d.execute(f"SELECT post_id, COUNT(*) FROM comments WHERE post_id IN ({qm}) GROUP BY post_id", ids)}
    liked = {r[0] for r in d.execute(f"SELECT post_id FROM likes WHERE user_id=? AND post_id IN ({qm})", (me(), *ids))}
    now = time.time(); out = []
    for r in rows:
        md = media.get(r["id"], [])
        if not md and not r["caption"]: continue                       # its files were deleted and it has no text
        out.append({"id": r["id"], "owner": r["owner"], "owner_admin": bool(r["oadm"]), "mine": r["user_id"] == me(),
                    "can_del": r["user_id"] == me() or is_admin(), "caption": r["caption"], "created": r["created"],
                    "media": md, "likes": lc.get(r["id"], 0), "liked": r["id"] in liked, "comments": cc.get(r["id"], 0),
                    "featured": r["story_until"] > now})
    return out, ids[-1], len(rows)

@app.route("/api/feed")
def feed():
    need_login()
    before = request.args.get("before", type=int)
    lim = min(max(request.args.get("limit", FEED_PAGE, type=int), 1), 20)
    posts, last, n = feed_rows("WHERE p.id < ?", (before,), lim) if before else feed_rows("", (), lim)
    return jsonify(posts=posts, last=last, more=(n == lim))

@app.route("/api/posts/<int:pid>")
def post_one(pid):
    need_login()
    posts, _, _ = feed_rows("WHERE p.id=?", (pid,), 1)
    if not posts: abort(404)
    return jsonify(post=posts[0])

@app.route("/api/posts", methods=["POST"])
def post_create():
    need_login()
    if rate_limited("post:%s" % me(), limit=20): return jsonify(error="Slow down a little."), 429
    cap = request.form.get("caption", "").strip()[:2200]
    ids = []
    for x in request.form.get("media", "").split(","):
        if x.strip().isdigit() and int(x) not in ids: ids.append(int(x))
    ids = ids[:10]
    if not ids and not cap: return jsonify(error="Add a caption or some media."), 400
    found = {}
    if ids:
        qm = ",".join("?" * len(ids))
        found = {r["id"]: r["user_id"] for r in db().execute(f"SELECT id, user_id FROM media WHERE id IN ({qm})", ids)}
        if len(found) != len(ids) or any(u != me() and not is_admin() for u in found.values()):
            return jsonify(error="Some files are not available to post."), 400
    owned = request.form.get("owned") == "1"
    cur = db().execute("INSERT INTO posts(user_id, caption, created) VALUES(?,?,?)", (me(), cap, time.time()))
    pid = cur.lastrowid
    for i, mid in enumerate(ids):
        db().execute("INSERT INTO post_media(post_id, media_id, pos, owned) VALUES(?,?,?,?)",
                     (pid, mid, i, int(owned and found[mid] == me())))
    db().commit(); audit("post", f"#{pid} ({len(ids)} files)")
    return jsonify(ok=True, id=pid)

def drop_posts(where, args):
    d = db()
    for (pid,) in d.execute(f"SELECT id FROM posts WHERE {where}", args).fetchall():
        owned = [r[0] for r in d.execute("""SELECT m.stored FROM post_media pm JOIN media m ON m.id=pm.media_id WHERE pm.post_id=? AND pm.owned=1
            AND NOT EXISTS(SELECT 1 FROM post_media o WHERE o.media_id=pm.media_id AND o.post_id<>pm.post_id)""", (pid,))]
        for r in d.execute("""SELECT pm.media_id FROM post_media pm WHERE pm.post_id=? AND pm.owned=1
            AND NOT EXISTS(SELECT 1 FROM post_media o WHERE o.media_id=pm.media_id AND o.post_id<>pm.post_id)""", (pid,)).fetchall():
            d.execute("DELETE FROM media WHERE id=?", (r[0],))
        for s in owned: purge(s)
        for t in ("post_media", "likes", "comments"): d.execute(f"DELETE FROM {t} WHERE post_id=?", (pid,))
        d.execute("DELETE FROM posts WHERE id=?", (pid,))
    d.commit()

@app.route("/api/posts/<int:pid>/delete", methods=["POST"])
def post_delete(pid):
    need_login()
    r = db().execute("SELECT user_id FROM posts WHERE id=?", (pid,)).fetchone()
    if not r: abort(404)
    if r["user_id"] != me() and not is_admin(): abort(403)
    drop_posts("id=?", (pid,)); audit("post_delete", f"#{pid}")
    return jsonify(ok=True)

@app.route("/api/posts/<int:pid>/like", methods=["POST"])
def post_like(pid):
    need_login()
    if not db().execute("SELECT 1 FROM posts WHERE id=?", (pid,)).fetchone(): abort(404)
    if db().execute("SELECT 1 FROM likes WHERE post_id=? AND user_id=?", (pid, me())).fetchone():
        db().execute("DELETE FROM likes WHERE post_id=? AND user_id=?", (pid, me())); liked = False
    else:
        db().execute("INSERT INTO likes(post_id, user_id) VALUES(?,?)", (pid, me())); liked = True
    db().commit()
    n = db().execute("SELECT COUNT(*) FROM likes WHERE post_id=?", (pid,)).fetchone()[0]
    return jsonify(liked=liked, count=n)

@app.route("/api/posts/<int:pid>/comments")
def comments_list(pid):
    need_login()
    rows = db().execute("""SELECT c.id, c.text, c.created, c.user_id, u.name FROM comments c JOIN users u ON u.id=c.user_id
        WHERE c.post_id=? ORDER BY c.id LIMIT 300""", (pid,)).fetchall()
    owner = db().execute("SELECT user_id FROM posts WHERE id=?", (pid,)).fetchone()
    po = owner["user_id"] if owner else None
    return jsonify(comments=[{"id": r["id"], "user": r["name"], "text": r["text"], "created": r["created"],
                              "can_del": r["user_id"] == me() or po == me() or is_admin()} for r in rows])

@app.route("/api/posts/<int:pid>/comments", methods=["POST"])
def comment_add(pid):
    need_login()
    if rate_limited("cmt:%s" % me(), limit=15): return jsonify(error="Slow down a little."), 429
    text = request.form.get("text", "").strip()[:300]
    if not text: return jsonify(error="Write something first."), 400
    if not db().execute("SELECT 1 FROM posts WHERE id=?", (pid,)).fetchone(): abort(404)
    cur = db().execute("INSERT INTO comments(post_id, user_id, text, created) VALUES(?,?,?,?)", (pid, me(), text, time.time()))
    db().commit()
    return jsonify(ok=True, comment={"id": cur.lastrowid, "user": session["name"], "text": text, "created": time.time(), "can_del": True})

@app.route("/api/comments/<int:cid>/delete", methods=["POST"])
def comment_delete(cid):
    need_login()
    r = db().execute("SELECT c.user_id, p.user_id AS po FROM comments c JOIN posts p ON p.id=c.post_id WHERE c.id=?", (cid,)).fetchone()
    if not r: abort(404)
    if me() not in (r["user_id"], r["po"]) and not is_admin(): abort(403)
    db().execute("DELETE FROM comments WHERE id=?", (cid,)); db().commit()
    return jsonify(ok=True)

@app.route("/api/posts/<int:pid>/feature", methods=["POST"])
def post_feature(pid):
    need_admin()
    r = db().execute("SELECT story_until FROM posts WHERE id=?", (pid,)).fetchone()
    if not r: abort(404)
    on = r["story_until"] <= time.time()
    db().execute("UPDATE posts SET story_until=? WHERE id=?", (time.time() + STORY_HOURS * 3600 if on else 0, pid)); db().commit()
    return jsonify(ok=True, featured=on)

@app.route("/api/stories")
def stories():
    """Automatic stories: each admin's newest post (with media) plus any post an admin featured."""
    need_login(); now = time.time(); d = db()
    ids = {r[0] for r in d.execute("""SELECT MAX(p.id) FROM posts p JOIN users u ON u.id=p.user_id
        WHERE u.is_admin=1 AND p.created>? AND EXISTS(SELECT 1 FROM post_media pm JOIN media m ON m.id=pm.media_id WHERE pm.post_id=p.id)
        GROUP BY p.user_id""", (now - STORY_HOURS * 3600,)) if r[0]}
    ids |= {r[0] for r in d.execute("SELECT id FROM posts WHERE story_until>?", (now,))}
    if not ids: return jsonify(stories=[])
    posts, _, _ = feed_rows("WHERE p.id IN (%s)" % ",".join("?" * len(ids)), tuple(ids), 40)
    out = []
    for p in posts:
        md = p["media"]
        if not md: continue
        clip = next((m for m in md if m["kind"] == "video" and m["ext"] in ("mp4", "webm")), None) \
            or next((m for m in md if m["kind"] == "image"), None) or md[0]
        out.append({"post_id": p["id"], "owner": p["owner"], "owner_admin": p["owner_admin"], "created": p["created"],
                    "featured": p["featured"], "count": len(md), "caption": p["caption"][:120], "clip": clip})
    out.sort(key=lambda s: (not s["owner_admin"], -s["created"]))
    return jsonify(stories=out)

@app.route("/preview/<name>")
def preview(name):
    """Feed-sized photo (max 1080 px, cached) so the feed loads quickly over Wi-Fi."""
    need_login()
    r = db().execute("SELECT kind, ext FROM media WHERE stored=?", (name,)).fetchone()
    if not r or r["kind"] != "image": abort(404)
    stem = name.rsplit(".", 1)[0]; dst = os.path.join(PREV, stem + ".jpg")
    if not os.path.exists(dst):
        try:
            if r["ext"] == "gif": raise ValueError("animated")
            from PIL import Image, ImageOps
            os.makedirs(PREV, exist_ok=True)
            with Image.open(fpath(name)) as im:
                im = ImageOps.exif_transpose(im); im.thumbnail((1080, 1080)); im.convert("RGB").save(dst + ".part", "JPEG", quality=80)
            os.replace(dst + ".part", dst)
        except Exception:
            return redirect("/media/" + name)
    return send_from_directory(PREV, stem + ".jpg", max_age=86400)

@app.route("/sw.js")
def service_worker():
    r = send_from_directory(WEB, "sw.js", max_age=0)
    r.headers["Service-Worker-Allowed"] = "/"; r.headers["Cache-Control"] = "no-cache"
    return r

@app.route("/manifest.json")
def manifest():
    return jsonify(name="Photogram", short_name="Photogram", start_url="/", display="standalone",
                   background_color="#102343", theme_color="#102343",
                   icons=[{"src": "/favicon.ico", "sizes": "any", "type": "image/svg+xml"}])



# ---------- run ----------
def lan_ip():
    for target in ("8.8.8.8", "10.255.255.255"):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect((target, 1)); ip = s.getsockname()[0]; s.close()
            if not ip.startswith("127."): return ip
        except OSError: pass
    for cmd, rx in ((["ifconfig"], r"inet (?:addr:)?(\d+\.\d+\.\d+\.\d+)"), (["ip", "-4", "addr"], r"inet (\d+\.\d+\.\d+\.\d+)")):
        try:                                   # Termux often blocks the socket trick above
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=3).stdout
            for ip in re.findall(rx, out):
                if not ip.startswith("127."): return ip
        except Exception: pass
    return "127.0.0.1"

def choose_places():
    """Terminal: pick one saved place, all of them, or browse for another. Returns a list of folders or None."""
    while True:
        places = [d for d in all_places() if os.path.isdir(d)]
        print("\n  Import from:")
        for i, d in enumerate(places, 1): print(f"   {i}) {d}   ({count_media(d)} media files)")
        print("   a) ALL the places above      b) browse for another folder")
        print("   s) browse and SAVE a new place to this list      q) back")
        c = input("  > ").strip().lower()
        if c == "q": return None
        if c == "a" and places: return places
        if c.isdigit() and 1 <= int(c) <= len(places): return [places[int(c) - 1]]
        if c in ("b", "s"):
            f = browse(CFG.get("last_import") or IMPORT_DIR)
            if f:
                if c == "s" and f not in all_places():
                    CFG["import_dirs"] = list(CFG.get("import_dirs") or []) + [f]; cfg_save(CFG); print(f"   Saved {f}")
                else: return [f]

def terminal_import(folders):
    """Import one or more folders from the terminal. Returns True if it ran."""
    c = sqlite3.connect(DB, timeout=10)
    adm = c.execute("SELECT id, name FROM users WHERE is_admin=1 ORDER BY id LIMIT 1").fetchone(); c.close()
    if not adm:
        print("\n   No account exists yet, so the files would have no owner."
              "\n   Start the server, create your account in the browser (the first account is the admin),"
              "\n   then run this again.\n"); return False
    n = sum(count_media(f) for f in folders)
    if not n:
        print("\n   No media files found in: " + ", ".join(folders) + "\n"); return False
    print(f"\n   Found about {n} media file(s) in {len(folders)} place(s).")
    print("   Each subfolder becomes a series. Files are added to the account: " + adm[1])
    m = input(f"   Mode: 'move' takes the files into the library, 'link' leaves them where they are. [Enter = {IMPORT_MODE}]: ").strip().lower()
    mode = "link" if m.startswith("l") else "move" if m.startswith("m") else IMPORT_MODE
    sname = input("   Put files that are directly in these folders into a series named (blank = no series): ").strip()
    if mode == "move" and input("   This will MOVE the files out of the folders above. Continue? [Y/n]: ").strip().lower() not in ("", "y", "yes"):
        print("   Cancelled.\n"); return False
    print("   Importing...")
    IMPORT.update(state="running", done=0, skipped=0, msg="")
    run_import(adm[0], adm[1], "terminal", folders, mode, sname or None, echo=True)
    print(f"\n   Done: {IMPORT['done']} added, {IMPORT['skipped']} skipped. {IMPORT['msg']}\n")
    CFG["last_import"] = folders[0]; cfg_save(CFG)
    return True

def menu():
    while True:
        print("\n==================== Photogram ====================")
        print(f"  Files are stored in : {DATA}")
        print(f"  Import places       : {len(all_places())} saved, default mode {IMPORT_MODE}")
        if LIBRARY != UPLOADS: print(f"  New media stored in : {LIBRARY}")
        print(f"  Port                : {PORT}" + (f"     Auto-scan: every {AUTO_SCAN_MIN:g} min" if AUTO_SCAN_MIN else ""))
        print("---------------------------------------------------")
        print("   1) Start the server")
        print("   2) Import files from a folder, then start")
        print("   3) Change settings")
        print("   4) Quit")
        c = input("  Choose 1-4 [Enter = 1]: ").strip()
        if c in ("", "1"): return
        if c == "2":
            f = choose_places()
            if f and terminal_import(f): return
        elif c == "3":
            settings_wizard(cfg_load()[0])
            print("   Restarting with the new settings...\n")
            os.execv(sys.executable, [sys.executable] + [a for a in sys.argv if a != "--setup"])
        elif c == "4": raise SystemExit

def main():
    init_db()
    if "--reset-pin" in sys.argv:                      # forgot the admin PIN: python server2.py --reset-pin
        name = input("Account name: ").strip(); pin = input("New PIN (4-8 digits): ").strip()
        c = sqlite3.connect(DB, timeout=10)
        u = c.execute("SELECT id FROM users WHERE name=?", (name,)).fetchone()
        if not u or not (pin.isdigit() and 4 <= len(pin) <= 8): raise SystemExit("Unknown account or invalid PIN.")
        salt = secrets.token_hex(8)
        c.execute("UPDATE users SET salt=?, pin_hash=? WHERE id=?", (salt, hash_pin(pin, salt), u[0])); c.commit(); c.close()
        raise SystemExit("PIN changed. Start the server normally and sign in.")
    if INTERACTIVE and __name__ == "__main__": menu()
    threading.Thread(target=sweeper, daemon=True).start()
    if AUTO_SCAN_MIN > 0: threading.Thread(target=auto_scanner, daemon=True).start()
    try:
        from waitress import serve
    except ImportError:
        raise SystemExit("Waitress is required for production use:  pip install waitress")
    log.info("Photogram on http://%s:%s  (data: %s)", lan_ip(), PORT, DATA)
    log.info("Invite code for new accounts: %s", INVITE)
    log.info("Import places (%s mode): %s", IMPORT_MODE, ", ".join(all_places()))
    if AUTO_SCAN_MIN > 0: log.info("Auto-scan every %g minute(s)", AUTO_SCAN_MIN)
    log.info("ffmpeg: %s", "found (video thumbnails, MKV/MOV playback)" if FFMPEG else "not found (optional)")
    serve(app, host=HOST, port=PORT, threads=16, connection_limit=200,
          max_request_body_size=REQ_LIMIT + 1024 * 1024, channel_timeout=300, ident="photogram")

if __name__ == "__main__":
    try: main()
    except (KeyboardInterrupt, EOFError): print("\nStopped.")
