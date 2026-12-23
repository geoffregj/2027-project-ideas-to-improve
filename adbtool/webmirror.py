#!/usr/bin/env python3
"""
webmirror.py - mirror the phone into a web browser and control it.

Put this file next to adbtool.py. Pure stdlib (no pip installs).
adbtool.py -> Screenshot / record / mirror -> "Mirror to a web browser".

What the page does:
  * live screen (screenshot loop, only runs while a browser tab is watching)
  * click = tap, click-drag = swipe, hold = long-press, mouse wheel = scroll
  * Back / Home / Recents / Power / Volume / Notifications buttons
  * type on your keyboard and it goes into the phone's focused text box
  * launch any installed app from a searchable list
  * open any web address in the phone's own browser

Security: a random token is part of the link, and by default only THIS computer
can open it. Choosing LAN access lets other devices on your Wi-Fi in, but anyone
with the link then controls the phone, so only do that on a network you trust.
"""

import json
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

import common as cm

KEYS = {"back": 4, "home": 3, "recents": 187, "power": 26, "wake": 224,
        "volup": 24, "voldown": 25, "enter": 66, "backspace": 67, "delete": 112,
        "tab": 61, "up": 19, "down": 20, "left": 21, "right": 22, "menu": 82,
        "mute": 164, "playpause": 85}

PAGE = r"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Phone mirror</title>
<style>
:root{--bg:#0e1116;--card:#171b22;--line:#2a313c;--fg:#e6e9ef;--dim:#8b94a3;--acc:#3ea6ff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px system-ui,sans-serif;
display:flex;gap:16px;padding:16px;height:100vh;overflow:hidden}
#stage{flex:1;display:flex;flex-direction:column;align-items:center;min-width:0}
#screenwrap{flex:1;min-height:0;display:flex;align-items:center;justify-content:center;width:100%}
#screen{max-height:100%;max-width:100%;border-radius:14px;border:2px solid var(--line);background:#000;
cursor:crosshair;touch-action:none;user-select:none;-webkit-user-drag:none}
#bar{display:flex;gap:8px;margin-top:10px;flex-wrap:wrap;justify-content:center}
button{background:var(--card);color:var(--fg);border:1px solid var(--line);border-radius:10px;
padding:9px 14px;font-size:14px;cursor:pointer}button:hover{border-color:var(--acc)}
button:active{background:#222a35}
#side{width:310px;display:flex;flex-direction:column;gap:12px;min-height:0}
.box{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px}
.box h3{margin:0 0 8px;font-size:12px;letter-spacing:.08em;text-transform:uppercase;color:var(--dim)}
input{width:100%;background:var(--bg);color:var(--fg);border:1px solid var(--line);border-radius:8px;
padding:9px;font-size:14px}input:focus{outline:none;border-color:var(--acc)}
.row{display:flex;gap:6px}.row button{white-space:nowrap}
#apps{flex:1;min-height:0;display:flex;flex-direction:column}
#list{overflow:auto;margin-top:8px;flex:1}
.app{padding:7px 8px;border-radius:8px;cursor:pointer;font-size:13px;word-break:break-all}
.app:hover{background:#222a35}.app small{color:var(--dim);display:block}
#stat{font-size:12px;color:var(--dim);margin-top:6px}
@media(max-width:800px){body{flex-direction:column;overflow:auto;height:auto}#side{width:100%}
#screen{max-height:70vh}}
</style></head><body>
<div id="stage"><div id="screenwrap"><img id="screen" alt="phone screen" draggable="false"></div>
<div id="bar">
<button data-k="back">&#9664; Back</button><button data-k="home">&#9679; Home</button>
<button data-k="recents">&#9632; Recents</button><button data-k="wake">Wake</button>
<button data-k="power">Power</button><button data-k="voldown">Vol &minus;</button>
<button data-k="volup">Vol +</button><button id="notif">Notifications</button></div>
<div id="stat">connecting...</div></div>
<div id="side">
<div class="box"><h3>Open a web address on the phone</h3><div class="row">
<input id="url" placeholder="example.com or https://..."><button id="go">Go</button></div></div>
<div class="box"><h3>Send text to the phone</h3><div class="row">
<input id="txt" placeholder="type, press Enter to send"><button id="send">Send</button></div>
<div id="stat2" style="font-size:12px;color:var(--dim);margin-top:6px">
Tip: click the phone screen first, then just type on your keyboard.</div></div>
<div class="box" id="apps"><h3>Apps</h3><input id="q" placeholder="search apps...">
<div id="list"></div></div></div>
<script>
const T=new URLSearchParams(location.search).get('t')||'';
const $=id=>document.getElementById(id);
const img=$('screen'),stat=$('stat');
function api(action,data={}){return fetch('/api?t='+T,{method:'POST',
headers:{'Content-Type':'application/json'},body:JSON.stringify({action,...data})}).then(r=>r.json()).catch(()=>({}))}
// ---- frames: long-poll for the next frame ----
let seq=0,frames=0,t0=Date.now();
async function loop(){
 while(true){
  try{
   const r=await fetch('/frame?t='+T+'&after='+seq);
   if(r.status===204){continue}
   if(!r.ok){stat.textContent='phone error: '+(await r.text())+' - retrying';await new Promise(s=>setTimeout(s,1500));continue}
   seq=+r.headers.get('X-Seq')||seq;const b=await r.blob();
   const old=img.src;img.src=URL.createObjectURL(b);if(old.startsWith('blob:'))URL.revokeObjectURL(old);
   frames++;const dt=(Date.now()-t0)/1000;
   if(dt>2){stat.textContent=(frames/dt).toFixed(1)+' fps  -  '+img.naturalWidth+'x'+img.naturalHeight;frames=0;t0=Date.now()}
  }catch(e){stat.textContent='disconnected - retrying';await new Promise(s=>setTimeout(s,1500))}
 }
}
loop();
// ---- mouse / touch -> tap, swipe, long-press ----
function pt(e){const r=img.getBoundingClientRect();
 return{x:Math.round((e.clientX-r.left)*img.naturalWidth/r.width),
        y:Math.round((e.clientY-r.top)*img.naturalHeight/r.height)}}
let down=null;
img.addEventListener('pointerdown',e=>{e.preventDefault();img.setPointerCapture(e.pointerId);
 down={...pt(e),t:Date.now(),cx:e.clientX,cy:e.clientY};img.focus()});
img.addEventListener('pointerup',e=>{if(!down)return;const u=pt(e),ms=Date.now()-down.t;
 const moved=Math.hypot(e.clientX-down.cx,e.clientY-down.cy);
 if(moved<8&&ms<450)api('tap',{x:down.x,y:down.y});
 else api('swipe',{x1:down.x,y1:down.y,x2:moved<8?down.x:u.x,y2:moved<8?down.y:u.y,ms:Math.max(80,Math.min(ms,2500))});
 down=null});
img.addEventListener('wheel',e=>{e.preventDefault();const w=img.naturalWidth,h=img.naturalHeight,
 d=e.deltaY>0?1:-1;api('swipe',{x1:w/2|0,y1:(h*(d>0?.65:.35))|0,x2:w/2|0,y2:(h*(d>0?.35:.65))|0,ms:220})},{passive:false});
img.tabIndex=0;
img.addEventListener('keydown',e=>{
 const m={Enter:'enter',Backspace:'backspace',Delete:'delete',Tab:'tab',ArrowUp:'up',ArrowDown:'down',ArrowLeft:'left',ArrowRight:'right',Escape:'back'};
 if(m[e.key]){e.preventDefault();api('key',{name:m[e.key]})}
 else if(e.key.length===1&&!e.ctrlKey&&!e.metaKey){e.preventDefault();api('text',{text:e.key})}});
// ---- buttons ----
document.querySelectorAll('[data-k]').forEach(b=>b.onclick=()=>api('key',{name:b.dataset.k}));
$('notif').onclick=()=>api('notifications');
$('go').onclick=()=>{const v=$('url').value.trim();if(v)api('url',{url:v})};
$('url').onkeydown=e=>{if(e.key==='Enter')$('go').click()};
$('send').onclick=()=>{const v=$('txt').value;if(v){api('text',{text:v});$('txt').value=''}};
$('txt').onkeydown=e=>{if(e.key==='Enter')$('send').click()};
// ---- apps ----
let apps=[];
function render(){const q=$('q').value.toLowerCase();$('list').innerHTML='';
 apps.filter(a=>a.toLowerCase().includes(q)).slice(0,300).forEach(p=>{
  const d=document.createElement('div');d.className='app';
  const parts=p.split('.');d.innerHTML=parts[parts.length-1]+'<small>'+p+'</small>';
  d.onclick=()=>api('launch',{pkg:p});$('list').appendChild(d)})}
$('q').oninput=render;
api('apps').then(r=>{apps=r.apps||[];render()});
</script></body></html>"""


class Mirror:
    """Owns the adb connection use, the frame cache and the input lock."""

    def __init__(self, adb):
        self.adb = adb
        self.lock = threading.Lock()          # serialises input commands
        self.cond = threading.Condition()
        self.frame = b""
        self.seq = 0
        self.last_view = 0.0
        self.error = ""
        self.running = True
        self._apps = None

    # ---- frames ----
    def grab(self):
        import subprocess
        def run(cmd):
            try:
                return subprocess.run(cmd, capture_output=True, timeout=25)
            except subprocess.TimeoutExpired:
                return None
        p = run(self.adb.base() + ["exec-out", "screencap", "-p"])
        if p is not None and p.returncode == 0 and p.stdout.startswith(b"\x89PNG"):
            return p.stdout, ""
        first = "timed out" if p is None else (p.stderr.decode(errors="replace").strip()
                                               or f"returned {len(p.stdout)} bytes, not a PNG")
        # fallback: save on the phone, then read it back
        tmp = "/data/local/tmp/_wm.png"
        run(self.adb.base() + ["shell", f"screencap -p {tmp}"])
        p2 = run(self.adb.base() + ["exec-out", f"cat {tmp}"])
        if p2 is not None and p2.returncode == 0 and p2.stdout.startswith(b"\x89PNG"):
            return p2.stdout, ""
        return None, "screencap failed: " + first
    def frame_loop(self):
        while self.running:
            if time.time() - self.last_view > 8:      # nobody watching: stay idle, save battery
                time.sleep(0.3)
                continue
            data, err = self.grab()
            with self.cond:
                if data:
                    self.frame, self.error = data, ""
                    self.seq += 1
                else:
                    if err != self.error:
                        cm.err(err)
                    self.error = err
                self.cond.notify_all()
            if not data:
                time.sleep(1.5)

    def wait_frame(self, after, timeout=15):
        self.last_view = time.time()
        with self.cond:
            if self.seq <= after and self.running:
                self.cond.wait(timeout)
            return self.frame, self.seq, self.error

    # ---- input ----
    def sh(self, *args):
        with self.lock:
            return self.adb.shell(*args, timeout=20)

    def action(self, d):
        a = d.get("action")
        if a == "tap":
            self.sh("input", "tap", int(d["x"]), int(d["y"]))
        elif a == "swipe":
            self.sh("input", "swipe", int(d["x1"]), int(d["y1"]), int(d["x2"]), int(d["y2"]),
                    max(50, min(int(d.get("ms", 200)), 3000)))
        elif a == "key":
            code = KEYS.get(d.get("name"))
            if code:
                self.sh("input", "keyevent", code)
        elif a == "text":
            text = str(d.get("text", ""))[:500]
            # `input text` wants %s for spaces; real newlines are sent as Enter
            for i, line in enumerate(text.split("\n")):
                if i:
                    self.sh("input", "keyevent", 66)
                if line:
                    self.sh("input", "text", line.replace(" ", "%s"))
        elif a == "notifications":
            self.sh("cmd", "statusbar", "expand-notifications")
        elif a == "url":
            url = str(d.get("url", "")).strip()
            if url and not re.match(r"^[a-z][a-z0-9+.-]*:", url, re.I):
                url = "https://" + url
            if url:
                self.sh("am", "start", "-a", "android.intent.action.VIEW", "-d", url)
        elif a == "launch":
            pkg = str(d.get("pkg", ""))
            if re.match(r"^[A-Za-z][\w.]*$", pkg):
                with self.lock:
                    self.adb.open_app(pkg)
        elif a == "apps":
            return {"apps": self.apps()}
        return {"ok": True}

    def apps(self):
        if self._apps is None:
            pk = set()
            rc, out, _ = self.adb.shell("cmd", "package", "query-activities", "--brief", "-a",
                                        "android.intent.action.MAIN", "-c",
                                        "android.intent.category.LAUNCHER", timeout=40)
            for line in out.splitlines():
                m = re.match(r"^\s*([A-Za-z][\w.]*)/", line)
                if m:
                    pk.add(m.group(1))
            if not pk:                                  # older phones: fall back to user-installed apps
                rc, out, _ = self.adb.shell("pm", "list", "packages", "-3", timeout=40)
                pk = {l.split(":", 1)[1].strip() for l in out.splitlines() if l.startswith("package:")}
            self._apps = sorted(pk)
        return self._apps


def make_handler(mirror, token):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _ok(self):
            q = parse_qs(urlparse(self.path).query)
            if token and q.get("t", [""])[0] != token:
                self.send_response(403)
                self.end_headers()
                self.wfile.write(b"bad token")
                return None
            return q

        def do_GET(self):
            path = urlparse(self.path).path
            q = self._ok()
            if q is None:
                return
            if path == "/":
                body = PAGE.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif path == "/frame":
                after = int(q.get("after", ["0"])[0] or 0)
                data, seq, err = mirror.wait_frame(after)
                if seq <= after or not data:
                    if err:
                        body = err.encode()
                        self.send_response(502)
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
                    else:
                        self.send_response(204)
                        self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("X-Seq", str(seq))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            else:
                self.send_response(404)
                self.end_headers()

        def do_POST(self):
            if self._ok() is None:
                return
            n = int(self.headers.get("Content-Length") or 0)
            try:
                res = mirror.action(json.loads(self.rfile.read(n) or b"{}"))
            except Exception as e:                       # bad input must never kill the server
                res = {"ok": False, "error": str(e)}
            body = json.dumps(res).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return H


def run(adb, lan=False, port=8765, use_token=False):
    """Start the mirror. Blocks until Ctrl+C. Returns when stopped."""
    token = secrets.token_urlsafe(9) if use_token else ""     # no token = plain short link
    suffix = f"/?t={token}" if token else ""
    mirror = Mirror(adb)
    bind = "0.0.0.0" if lan else "127.0.0.1"
    try:
        server = ThreadingHTTPServer((bind, port), make_handler(mirror, token))
    except OSError as e:
        cm.err(f"Could not start on port {port}: {e}")
        return
    server.daemon_threads = True
    threading.Thread(target=mirror.frame_loop, daemon=True).start()

    cm.section("Phone mirror is running")
    cm.ok(f"This computer:  http://127.0.0.1:{port}{suffix}")
    if lan:
        for ip in cm.lan_ips() if hasattr(cm, "lan_ips") else []:
            cm.ok(f"Other devices:  http://{ip}:{port}{suffix}")
        cm.warn("Anyone on this Wi-Fi who opens that address controls the phone. Press Ctrl+C when you are done.")
        cm.dim("Termux: run 'termux-wake-lock' first (or pull down the Termux notification and tap Acquire wakelock),")
        cm.dim("otherwise Android may freeze Termux when you leave it and the mirror stops.")
    else:
        cm.dim("Only this computer can open it. Press Ctrl+C to stop.")
    cm.dim("Secure screens (banking apps, some password fields) show black - Android blocks capture.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        mirror.running = False
        with mirror.cond:
            mirror.cond.notify_all()
        server.shutdown()
        server.server_close()
        cm.ok("Mirror stopped.")
