#!/usr/bin/env python3
"""
ADBTool v1.0 - interactive adb toolkit (Linux Mint, Windows, Termux). Pure stdlib.

Needs:  adb   (Mint: sudo apt install adb  |  Termux: pkg install android-tools)
Files:  adbtool.py + adbcore.py + common.py + apps_db.json   (keep them together)

Run:    python3 adbtool.py             menu (asks setup questions the first time)
        python3 adbtool.py --setup     ask the setup questions again
        python3 adbtool.py --yes       never ask setup questions, use saved/default settings
        python3 adbtool.py --serial X  start on a specific device
        python3 adbtool.py --no-color  plain text

Settings you answer are saved in adbtool_config.json next to this file.
Everything done to your apps is logged in <data folder>/actions.jsonl (powers undo).
"""

import os
import posixpath
import shutil
import subprocess
import sys
import time

import adbcore as core
import common as cm

HERE = os.path.dirname(os.path.abspath(__file__))
CFG_PATH = os.path.join(HERE, "adbtool_config.json")
DB_PATH = os.path.join(HERE, "apps_db.json")
VERSION = "1.0"

DEFAULTS = {
    "adb_path": "",                 # blank = find adb on PATH
    "data_dir": "~/adbtool_data",
    "screenshot_dir": "", "recording_dir": "", "backup_dir": "", "pull_dir": "",
    "colour": "yes",
    "confirm_safe": "yes",          # ask y/n even before touching SAFE apps
    "show_commands": "no",          # print every adb command (learning mode)
    "record_seconds": "30",
    "logcat_lines": "200",
    "last_serial": "",
    "last_backup": "",
    "devices": {},                  # serial -> {"name": nickname}
    "wireless_saved": [],           # recent host:port addresses
}

# (key, description, kind)   kind: None=text, "yn"=yes/no, "int"=number
SETTING_META = [
    ("adb_path", "Path to adb (blank = automatic)", None),
    ("data_dir", "Main data folder (logs, backups, screenshots...)", None),
    ("screenshot_dir", "Screenshots folder (blank = inside data folder)", None),
    ("recording_dir", "Screen recordings folder (blank = inside data folder)", None),
    ("backup_dir", "Backups folder (blank = inside data folder)", None),
    ("pull_dir", "Files pulled from the phone go to (blank = inside data folder)", None),
    ("colour", "Colours", "yn"),
    ("confirm_safe", "Ask before touching SAFE apps", "yn"),
    ("show_commands", "Print every adb command (learning mode)", "yn"),
    ("record_seconds", "Default screen-record length in seconds (1-180)", "int"),
    ("logcat_lines", "Lines shown by 'last N log lines'", "int"),
]


class Ctx:
    cfg = {}
    adb = None
    db = None
    log = None
    deb = None
    info = {}


CTX = Ctx()


# ══════════════════════════════════════════════════════════
# CONFIG & PATHS
# ══════════════════════════════════════════════════════════
def load_cfg():
    cfg = dict(DEFAULTS)
    saved = cm.load_json(CFG_PATH, None)
    found = isinstance(saved, dict)
    if found:
        cfg.update(saved)
    cfg["devices"] = dict(cfg.get("devices") or {})
    cfg["wireless_saved"] = list(cfg.get("wireless_saved") or [])
    return cfg, found


def save_cfg():
    cm.save_json(CFG_PATH, CTX.cfg)


def apply_colour():
    on = CTX.cfg.get("colour") == "yes" and sys.stdout.isatty() and "--no-color" not in sys.argv \
        and not os.environ.get("NO_COLOR")
    cm.set_colour(on)


def data_dir():
    path = os.path.expanduser(CTX.cfg["data_dir"])
    os.makedirs(path, exist_ok=True)
    return path


def sub_dir(key, name):
    path = os.path.expanduser(CTX.cfg.get(key) or os.path.join(data_dir(), name))
    os.makedirs(path, exist_ok=True)
    return path


def yn(value):
    return "yes" if str(value).lower().startswith("y") else "no"


def wizard():
    """First-run questions (server2.py style): Enter keeps the value in brackets."""
    cfg = CTX.cfg
    cm.banner("ADBTool setup", "Press Enter to keep the value in brackets. Change any of it later in 14) Settings.")
    found = core.find_adb(cfg["adb_path"])
    print()
    cm.info(f"adb found: {found or 'NOT FOUND'}")
    if not found:
        for line in core.install_help():
            cm.dim(line)
    val = cm.ask("Path to adb (Enter = automatic)", cfg["adb_path"] or "automatic")
    cfg["adb_path"] = "" if val == "automatic" else val
    cfg["data_dir"] = cm.ask("Where should logs, backups and screenshots go?", cfg["data_dir"])
    cfg["colour"] = yn(cm.ask("Use colours? (yes/no)", cfg["colour"]))
    cfg["confirm_safe"] = yn(cm.ask("Ask for confirmation even for SAFE app actions? (yes/no)", cfg["confirm_safe"]))
    cfg["record_seconds"] = cm.ask("Default screen-record length in seconds?", cfg["record_seconds"])
    save_cfg()
    apply_colour()
    cm.ok("Settings saved.")


# ══════════════════════════════════════════════════════════
# DEVICE HANDLING
# ══════════════════════════════════════════════════════════
def device_name():
    serial = CTX.adb.serial
    nick = CTX.cfg["devices"].get(serial or "", {}).get("name")
    return nick or CTX.info.get("model") or serial or "?"


def status_line():
    if not CTX.adb or not CTX.adb.serial:
        return f"{cm.RED}○ no device connected{cm.R}"
    i = CTX.info
    batt = f"{i['battery']}%" if i.get("battery") is not None else ""
    parts = [device_name(), f"Android {i.get('android', '?')}", batt, i.get("ip", "")]
    line = f"{cm.GRN}● {' · '.join(p for p in parts if p)}{cm.R}"
    age = cm.age_text(CTX.cfg.get("last_backup", ""))
    line += f"   {cm.DIM}last backup: {age or 'never'}{cm.R}"
    return line


def explain_no_device(devices):
    cm.warn("No authorised device found.")
    for d in devices:
        cm.dim(f"{d['serial']}  [{d['state']}]")
    if any(d["state"] == "unauthorized" for d in devices):
        cm.info("A device shows UNAUTHORIZED: look at the PHONE - tap Allow on 'Allow USB debugging?'")
        cm.dim("Not showing? Unlock the phone, unplug/replug the cable, or revoke USB debugging authorisations in Developer options.")
        return
    cm.info("On the phone: Settings > About phone > tap 'Build number' 7 times, then")
    cm.info("Developer options > USB debugging (or Wireless debugging), plug in, tap Allow.")
    if cm.is_termux():
        cm.dim("In Termux use menu 2 (Wireless): pair, then connect to localhost:<port>.")
    else:
        cm.dim("No cable? Use menu 2 (Wireless).")


def use_device(dev):
    CTX.adb.serial = dev["serial"]
    CTX.info = CTX.adb.info()
    groups = CTX.db.groups_for(CTX.info.get("brand"), CTX.info.get("manufacturer"))
    CTX.deb = core.Debloater(CTX.adb, CTX.db, CTX.log, groups)
    CTX.cfg["last_serial"] = dev["serial"]
    save_cfg()


def select_device(interactive=True, quiet=False):
    devices = CTX.adb.list_devices()
    ready = [d for d in devices if d["state"] == "device"]
    if not ready:
        CTX.adb.serial, CTX.info, CTX.deb = None, {}, None
        if not quiet:
            explain_no_device(devices)
        return False
    chosen = None
    if len(ready) == 1:
        chosen = ready[0]
    else:
        last = [d for d in ready if d["serial"] == CTX.cfg.get("last_serial")]
        if last and not interactive:
            chosen = last[0]
        else:
            labels = [f"{CTX.cfg['devices'].get(d['serial'], {}).get('name') or d['model'] or '?'}  "
                      f"{cm.DIM}({d['serial']}){cm.R}" for d in ready]
            pick = cm.choose("Several devices - pick one", labels, default=1)
            if pick is None:
                return False
            chosen = ready[pick]
    use_device(chosen)
    return True


def need_device():
    if CTX.adb.serial and CTX.adb.state() == "device" and CTX.deb:
        return True
    cm.warn("No active device.")
    if select_device(quiet=False):
        return True
    cm.dim("Fix the connection with 1) Devices or 2) Wireless, then try again.")
    return False


def needs_device(fn):
    def wrapper():
        if need_device():
            fn()
    wrapper.__name__ = fn.__name__
    return wrapper


def get_state():
    return CTX.adb.package_state()


# ══════════════════════════════════════════════════════════
# 1. DEVICES   2. WIRELESS
# ══════════════════════════════════════════════════════════
def m_devices():
    while True:
        cm.section("Devices & connection")
        devices = CTX.adb.list_devices()
        if not devices:
            cm.warn("adb sees no devices.")
        for d in devices:
            mark = f"{cm.GRN}●{cm.R}" if d["serial"] == CTX.adb.serial else " "
            colour = cm.GRN if d["state"] == "device" else cm.YLW
            kind = "Wi-Fi" if d["wireless"] else "USB"
            nick = CTX.cfg["devices"].get(d["serial"], {}).get("name", "")
            print(f"  {mark} {d['model'] or '?':<16} {d['serial']:<26} {colour}{d['state']:<13}{cm.R} {cm.DIM}{kind} {nick}{cm.R}")
        pick = cm.choose("What now?", ["Pick / switch device", "Give the current device a nickname",
                                        "Restart the adb server (fixes flaky connections)"], default=1)
        if pick is None:
            return
        if pick == 0:
            select_device()
        elif pick == 1:
            if not need_device():
                continue
            name = cm.ask("Nickname (e.g. Tecno, Samsung)", device_name())
            CTX.cfg["devices"].setdefault(CTX.adb.serial, {})["name"] = name
            save_cfg()
            cm.ok(f"Saved as '{name}'.")
        else:
            CTX.adb.run_global("kill-server", timeout=15)
            rc, out, err = CTX.adb.run_global("start-server", timeout=30)
            cm.ok("adb server restarted.") if rc == 0 else cm.err(err or out)


def remember_addr(addr):
    saved = [a for a in CTX.cfg["wireless_saved"] if a != addr]
    CTX.cfg["wireless_saved"] = ([addr] + saved)[:5]
    save_cfg()


def m_wireless():
    while True:
        cm.section("Wireless debugging")
        ips = cm.lan_ips()
        cm.dim("This computer's IPs: " + (", ".join(ips) if ips else "none found"))
        if cm.is_termux():
            cm.dim("Termux controlling THIS phone: use localhost as the address.")
        cm.dim("Phone: Developer options > Wireless debugging (same Wi-Fi). The pairing port and the")
        cm.dim("connect port are DIFFERENT, and the connect port changes every time it is switched on.")
        pick = cm.choose("Wireless", ["Pair a device (pairing code, Android 11+)",
                                      "Connect to a device (IP:port)",
                                      "Switch the USB phone to Wi-Fi (adb tcpip, no pairing code)",
                                      "Reconnect a recent address",
                                      "Disconnect a wireless device"], default=2)
        if pick is None:
            return
        default_host = "localhost:" if cm.is_termux() else ""
        if pick == 0:
            hp = cm.ask("Pairing address IP:PORT (from 'Pair device with pairing code')", default_host or None)
            code = cm.ask("6-digit pairing code")
            if not hp or not code:
                continue
            good, text = CTX.adb.pair(hp, code)
            cm.ok(text) if good else cm.err(text)
            if good and cm.confirm("Connect now?", True):
                hp2 = cm.ask("Connect address IP:PORT (main Wireless debugging screen)",
                             hp.split(":")[0] + ":")
                if hp2:
                    do_connect(hp2)
        elif pick == 1:
            hp = cm.ask("Connect address IP:PORT", default_host or None)
            if hp:
                do_connect(hp)
        elif pick == 2:
            if not need_device():
                continue
            ip = CTX.adb.device_ip()
            if not ip:
                cm.err("Could not read the phone's Wi-Fi IP - is Wi-Fi on?")
                continue
            good, text = CTX.adb.tcpip(5555)
            cm.dim(text)
            if good:
                time.sleep(2)
                do_connect(f"{ip}:5555")
                cm.dim("You can unplug the cable now.")
        elif pick == 3:
            saved = CTX.cfg["wireless_saved"]
            if not saved:
                cm.warn("Nothing saved yet - connect once first.")
                continue
            i = cm.choose("Recent addresses", saved, default=1)
            if i is not None:
                do_connect(saved[i])
        else:
            wireless = [d for d in CTX.adb.list_devices() if d["wireless"]]
            if not wireless:
                cm.warn("No wireless devices connected.")
                continue
            i = cm.choose("Disconnect which?", [d["serial"] for d in wireless], default=1)
            if i is not None:
                cm.dim(CTX.adb.disconnect(wireless[i]["serial"]) or "Done.")
                select_device(quiet=True)


def do_connect(hostport):
    good, text = CTX.adb.connect(hostport)
    if good:
        cm.ok(text)
        remember_addr(hostport)
        select_device(interactive=True)
    else:
        cm.err(text)
        cm.dim("Connect port wrong? It changes each time Wireless debugging is toggled. Re-read it on the phone.")


# ══════════════════════════════════════════════════════════
# 3. DEVICE INFO (+ power)
# ══════════════════════════════════════════════════════════
@needs_device
def m_info():
    CTX.info = CTX.adb.info()
    i = CTX.info
    cm.section("Device information")
    rows = [("Name", device_name()), ("Brand / model", f"{i['brand']} {i['model']}".strip()),
            ("Android", f"{i['android']}  (API {i['sdk']})"), ("Build", i["build"]),
            ("Security patch", i["patch"]),
            ("Battery", f"{i['battery']}%  {i['charging']}" if i["battery"] is not None else "?"),
            ("Storage", f"{cm.human_size(i['storage_free'])} free of {cm.human_size(i['storage_total'])}"
             if i["storage_total"] else "?"),
            ("Wi-Fi IP", i["ip"] or "-"), ("Serial", i["serial"]),
            ("Device rules", ", ".join(CTX.deb.groups) or "none")]
    for label, value in rows:
        print(f"  {cm.CYN}{label:<15}{cm.R} {value}")
    pick = cm.choose("Power", ["Reboot", "Reboot to recovery", "Reboot to bootloader"], default=None)
    if pick is not None and cm.confirm(f"Really {['reboot', 'reboot to recovery', 'reboot to bootloader'][pick]}?"):
        args = [[], ["recovery"], ["bootloader"]][pick]
        cm.dim(str(CTX.adb.run("reboot", *args, timeout=20)[2] or "Sent."))


# ══════════════════════════════════════════════════════════
# 4. DEBLOAT   5. APP MANAGER   (shared list loop)
# ══════════════════════════════════════════════════════════
RISK_COLOUR = {"safe": "GRN", "caution": "YLW", "protected": "RED", "unknown": "BLU"}
ACTION_KEYS = {"u": "uninstall", "d": "disable", "r": "restore", "s": "stop", "c": "clear"}
CMD_HINT = {
    "uninstall": "adb shell pm uninstall --user 0 <pkg>",
    "disable": "adb shell pm disable-user --user 0 <pkg>",
    "restore": "adb shell pm enable <pkg>   (or: adb shell cmd package install-existing <pkg>)",
    "stop": "adb shell am force-stop <pkg>",
    "clear": "adb shell pm clear <pkg>",
}


def make_rows(pkgs, state):
    rows = []
    for pkg in pkgs:
        risk, note, cat, curated = CTX.deb.risk(pkg)
        rows.append({"pkg": pkg, "risk": risk, "note": note, "status": state.status(pkg), "curated": curated})
    return rows


def risk_tag(risk):
    colour = getattr(cm, RISK_COLOUR.get(risk, "WHT"))
    return f"{colour}{risk.upper():<10}{cm.R}"


def status_tag(status):
    colour = {"installed": cm.CYN, "disabled": cm.YLW, "removed": cm.RED}.get(status, cm.DIM)
    return f"{colour}{status}{cm.R}"


def print_rows(rows, first_number=1):
    for n, r in enumerate(rows, first_number):
        print(f"  {cm.B}{cm.CYN}{n:>3}{cm.R}  {risk_tag(r['risk'])} {r['pkg']:<46} {status_tag(r['status'])}")
        print(f"       {cm.DIM}{cm.trunc(r['note'], 100)}{cm.R}")


def parse_numbers(text, view):
    """'3'  '1,4,6'  '2-5'  ->  list of items from `view`, or None if unreadable."""
    picked = []
    for part in (text or "").strip().lower().split(","):
        part = part.strip()
        if "-" in part:
            a, _, b = part.partition("-")
            if not (a.isdigit() and b.isdigit()):
                return None
            picked += list(range(int(a) - 1, int(b)))
        elif part.isdigit():
            picked.append(int(part) - 1)
        else:
            return None
    if not picked or any(not 0 <= i < len(view) for i in picked):
        return None
    seen, items = set(), []
    for i in picked:
        if i not in seen:
            seen.add(i)
            items.append(view[i])
    return items


def parse_selection(text, view, everything):
    """Like parse_numbers, plus 'safe' (every installed SAFE app) and 'all'."""
    text = (text or "").strip().lower()
    if text == "safe":
        return [r for r in everything if r["risk"] == "safe" and r["status"] == "installed"]
    if text == "all":
        return list(everything)
    return parse_numbers(text, view)


def do_actions(action, rows):
    """Filter, confirm once, then perform. The safety rules are enforced again inside core."""
    targets = []
    for r in rows:
        if action in ("uninstall", "disable", "clear") and r["risk"] == "protected":
            cm.warn(f"{r['pkg']}: PROTECTED - skipped.")
        elif action in ("uninstall", "disable") and r["status"] != "installed":
            cm.dim(f"{r['pkg']}: already {r['status']} - skipped.")
        elif action == "restore" and r["status"] == "installed":
            cm.dim(f"{r['pkg']}: already installed - skipped.")
        elif r["status"] == "absent":
            cm.dim(f"{r['pkg']}: not on this phone - skipped.")
        else:
            targets.append(r)
    if not targets:
        return
    risky = [r for r in targets if r["risk"] in ("caution", "unknown")]
    print()
    for r in risky:
        cm.warn(f"{r['risk'].upper()}  {r['pkg']}\n      {r['note']}")
    word = action.capitalize()
    if action == "clear" or (action == "uninstall" and risky):
        approved = cm.confirm_typed(f"{word} {len(targets)} app(s)?")
    elif action in ("uninstall", "disable") and (risky or CTX.cfg["confirm_safe"] == "yes"):
        approved = cm.confirm(f"{word} {len(targets)} app(s)?", default=False)
    else:
        approved = True
    if not approved:
        cm.dim("Cancelled.")
        return
    cm.dim("$ " + CMD_HINT[action])
    good = 0
    for r in targets:
        ok, msg = CTX.deb.perform(r["pkg"], action, confirmed=True)
        good += ok
        (cm.ok if ok else cm.err)(f"{r['pkg']}: {msg}")
    cm.dim(f"{good}/{len(targets)} succeeded. Logged to actions.jsonl.")


def show_details(row):
    d = CTX.adb.details(row["pkg"])
    bits = [f"Version {d.get('version', '?')} ({d.get('version_code', '?')})"]
    if d.get("size"):
        bits.append(f"Size {d['size']}")
    bits.append("System app" if d.get("system_app") else "User-installed")
    if d.get("first_install"):
        bits.append(f"Installed {d['first_install']}")
    if d.get("last_update"):
        bits.append(f"Updated {d['last_update']}")
    cm.info(f"{row['pkg']}\n      " + "  ·  ".join(bits))


def mark_rule(row):
    if row["curated"]:
        cm.warn("This app has a database/device rule, which always wins. Edit apps_db.json to change it.")
        return
    i = cm.choose(f"Your own rule for {row['pkg']}", ["safe", "caution", "protected"], default=2)
    if i is None:
        return
    risk = ["safe", "caution", "protected"][i]
    if risk == "safe" and row["risk"] == "protected":
        if not cm.confirm_typed("This overrides the auto-protection. Are you sure?"):
            return
    note = cm.ask("Short note", "Your own rule") or "Your own rule"
    CTX.db.set_user_rule(row["pkg"], risk, note)
    cm.ok("Saved to user_rules.json.")


def apps_loop(title, get_rows):
    page, per_page = 0, 25
    while True:
        everything = get_rows()
        pages = max(1, (len(everything) + per_page - 1) // per_page)
        page = min(page, pages - 1)
        view = everything[page * per_page:(page + 1) * per_page]
        cm.section(f"{title}  ({len(everything)} apps" + (f", page {page + 1}/{pages}" if pages > 1 else "") + ")")
        if not view:
            cm.dim("Nothing to show.")
        print_rows(view)
        print(f"\n  {cm.DIM}u N uninstall · d N disable · r N restore · s N force-stop · c N clear data{cm.R}")
        print(f"  {cm.DIM}o N open on phone · i N details · p N pull APK · m N mark my own rule{cm.R}")
        print(f"  {cm.DIM}N = 3  or  1,4,6  or  2-5  or  safe  or  all   |   > next page · < previous · b back{cm.R}")
        raw = cm.ask("Command")
        if raw is None:
            continue
        raw = raw.strip()
        if raw.lower() in ("b", "back", "q", "0"):
            return
        if raw == ">":
            page = min(page + 1, pages - 1)
            continue
        if raw == "<":
            page = max(page - 1, 0)
            continue
        key, _, sel = raw.partition(" ")
        key = key.lower()
        if key not in ACTION_KEYS and key not in ("o", "i", "p", "m"):
            cm.warn("Format: u 3   d 1,2   r all   o 4   (b = back)")
            continue
        chosen = parse_selection(sel, view, everything)
        if not chosen:
            cm.warn("Couldn't read that selection.")
            continue
        if key in ("o", "i", "p", "m"):
            for row in chosen[:1]:
                if key == "o":
                    ok, msg = CTX.adb.open_app(row["pkg"])
                    (cm.ok if ok else cm.warn)(msg)
                elif key == "i":
                    show_details(row)
                elif key == "p":
                    files = CTX.adb.pull_apk(row["pkg"], sub_dir("pull_dir", "pulled") + os.sep + "apks")
                    cm.ok(f"Saved {len(files)} file(s) in {os.path.dirname(files[0])}") if files else cm.err("Could not pull the APK.")
                else:
                    mark_rule(row)
            cm.pause()
        else:
            do_actions(ACTION_KEYS[key], chosen)
            cm.pause()


@needs_device
def m_debloat():
    cats = list(CTX.db.categories.keys())
    while True:
        state = get_state()
        cm.section("Debloat - curated list")
        options = []
        for name in cats:
            on_phone = sum(1 for p in CTX.db.categories[name] if state.status(p) != "absent")
            options.append(f"{name}  {cm.DIM}({on_phone} on this phone){cm.R}")
        options.append(f"{cm.GRN}Disable ALL 'safe' apps found on this phone (preview first){cm.R}")
        options.append(f"{cm.BLU}Everything else on the phone that is NOT in the list (inspect first){cm.R}")
        pick = cm.choose("Pick a category", options, default=None)
        if pick is None:
            return
        if pick < len(cats):
            name = cats[pick]

            def rows_for(name=name):
                st = get_state()
                rows = make_rows(list(CTX.db.categories[name].keys()), st)
                return [r for r in rows if r["status"] != "absent"]
            apps_loop(name, rows_for)
        elif pick == len(cats):
            rows = []
            for name in cats:
                rows += [r for r in make_rows(list(CTX.db.categories[name].keys()), state)
                         if r["risk"] == "safe" and r["status"] == "installed"]
            unique = {r["pkg"]: r for r in rows}
            if not unique:
                cm.ok("No 'safe' apps left to disable.")
                cm.pause()
                continue
            print_rows(list(unique.values()))
            do_actions("disable", list(unique.values()))
            cm.pause()
        else:
            def rows_other():
                st = get_state()
                known = set(CTX.db.index)
                pkgs = sorted(p for p in st.universe if p not in known)
                rows = [r for r in make_rows(pkgs, st) if r["risk"] == "unknown"]
                return rows
            apps_loop("Not in the database", rows_other)


@needs_device
def m_appmgr():
    while True:
        cm.section("App manager")
        q = cm.ask("Search text (part of a package name; Enter = your installed apps; b = back)")
        if q and q.lower() == "b":
            return
        query = (q or "").lower()

        def rows_search(query=query):
            st = get_state()
            pkgs = sorted(st.third if not query else {p for p in st.universe if query in p.lower()})
            return make_rows(pkgs, st)
        apps_loop(f"Apps matching '{query}'" if query else "Your installed apps", rows_search)


# ══════════════════════════════════════════════════════════
# 6. APK
# ══════════════════════════════════════════════════════════
def find_apks():
    home = cm.HOME
    dirs = [os.getcwd(), os.path.join(home, "Downloads"), os.path.join(home, "storage", "downloads"),
            data_dir()]
    found = []
    for d in dirs:
        if os.path.isdir(d):
            for name in os.listdir(d):
                if name.lower().endswith(".apk"):
                    path = os.path.join(d, name)
                    if path not in found:
                        found.append(path)
    found.sort(key=os.path.getmtime, reverse=True)
    return found[:30]


@needs_device
def m_apk():
    pick = cm.choose("APK", ["Install an APK on the phone", "Extract (pull) an installed app's APK"], default=1)
    if pick is None:
        return
    if pick == 0:
        apks = find_apks()
        path = None
        if apks:
            labels = [f"{os.path.basename(a)}  {cm.DIM}{os.path.dirname(a).replace(cm.HOME, '~')}{cm.R}" for a in apks]
            i = cm.choose("APKs found", labels, default=1)
            path = apks[i] if i is not None else None
        if not path:
            path = cm.ask("Path to an .apk (blank = cancel)")
            path = os.path.expanduser(path) if path else None
        if not path or not os.path.isfile(path):
            cm.warn("No file chosen.")
            return
        cm.info(f"Installing {os.path.basename(path)} ...")
        rc = CTX.adb.install_apk(path)
        (cm.ok if rc == 0 else cm.err)("Installed." if rc == 0 else "Install failed (see message above).")
    else:
        q = cm.ask("App name/package contains", "")
        st = get_state()
        pkgs = sorted(p for p in st.universe if (q or "").lower() in p.lower() and st.status(p) != "removed")
        if not pkgs:
            cm.warn("No match.")
            return
        i = cm.choose("Which app?", pkgs[:30], default=1)
        if i is None:
            return
        dest = os.path.join(sub_dir("pull_dir", "pulled"), "apks")
        files = CTX.adb.pull_apk(pkgs[i], dest)
        cm.ok(f"Saved {len(files)} file(s) in {os.path.dirname(files[0])}") if files else cm.err("Could not pull.")


# ══════════════════════════════════════════════════════════
# 7. FILES
# ══════════════════════════════════════════════════════════
def pull_remote(remote):
    dest = sub_dir("pull_dir", "pulled")
    rc = CTX.adb.stream("pull", remote, dest)
    (cm.ok if rc == 0 else cm.err)(f"Saved to {dest}" if rc == 0 else "Pull failed.")


def browse_phone(start="/sdcard"):
    path = start
    while True:
        rc, out, err = CTX.adb.shell("ls", "-1p", path)
        if rc != 0:
            cm.err(err or out or f"Can't open {path}")
            if path in ("/", ""):
                return
            path = posixpath.dirname(path.rstrip("/")) or "/"
            continue
        names = [n for n in out.splitlines() if n.strip()]
        items = sorted(n for n in names if n.endswith("/")) + sorted(n for n in names if not n.endswith("/"))
        view = items[:60]
        print(f"\n  {cm.B}{path}{cm.R}  {cm.DIM}({len(items)} items){cm.R}")
        for i, name in enumerate(view, 1):
            colour = cm.BLU if name.endswith("/") else cm.WHT
            print(f"   {cm.CYN}{i:>2}{cm.R}  {colour}{name}{cm.R}")
        if len(items) > len(view):
            cm.dim(f"... {len(items) - len(view)} more not shown")
        print(f"  {cm.DIM}number = open/pull · u = up · . = pull this folder · q = back · or paste a path{cm.R}")
        raw = cm.ask(">")
        if not raw or raw.lower() == "q":
            return
        if raw == "u":
            path = posixpath.dirname(path.rstrip("/")) or "/"
        elif raw == ".":
            pull_remote(path)
        elif raw.startswith("/"):
            path = raw
        elif raw.isdigit() and 1 <= int(raw) <= len(view):
            name = view[int(raw) - 1]
            full = posixpath.join(path, name.rstrip("/"))
            if name.endswith("/"):
                path = full
            elif cm.confirm(f"Pull {name} to your computer?", True):
                pull_remote(full)
        else:
            cm.warn("Not understood.")


@needs_device
def m_files():
    pick = cm.choose("Files", ["Browse the phone (and pull files)", "Pull a path",
                               "Push a file to the phone"], default=1)
    if pick is None:
        return
    if pick == 0:
        browse_phone("/sdcard")
    elif pick == 1:
        remote = cm.ask("Path on the phone (e.g. /sdcard/DCIM)")
        if remote:
            pull_remote(remote)
    else:
        local = cm.ask("Local file or folder to push")
        local = os.path.expanduser(local) if local else ""
        if not local or not os.path.exists(local):
            cm.warn("That path doesn't exist.")
            return
        remote = cm.ask("Destination on the phone", "/sdcard/Download/")
        rc = CTX.adb.stream("push", local, remote)
        (cm.ok if rc == 0 else cm.err)("Pushed." if rc == 0 else "Push failed.")


# ══════════════════════════════════════════════════════════
# 8. SCREEN
# ══════════════════════════════════════════════════════════
@needs_device
def m_screen():
    pick = cm.choose("Screen", ["Screenshot", "Record the screen", "Mirror & control (scrcpy, needs a PC)",
                                  "Mirror to a web browser (control, open apps & URLs)"], default=1)
    if pick is None:
        return
    if pick == 0:
        dest = os.path.join(sub_dir("screenshot_dir", "screenshots"), f"screenshot_{cm.stamp()}.png")
        good = CTX.adb.screenshot(dest)
        cm.ok(f"Saved {dest}") if good else cm.err("Screenshot failed (secure screens like banking apps block it).")
    elif pick == 1:
        secs = cm.ask("Seconds to record (1-180)", CTX.cfg["record_seconds"])
        secs = int(secs) if secs and secs.isdigit() else 30
        secs = max(1, min(180, secs))
        dest = os.path.join(sub_dir("recording_dir", "recordings"), f"recording_{cm.stamp()}.mp4")
        cm.info(f"Recording {secs}s ... do your thing on the phone.")
        good, msg = CTX.adb.record(dest, secs)
        cm.ok(f"Saved {dest}") if good else cm.err(msg or "Recording failed.")
    elif pick == 3:
        import webmirror
        webmirror.run(CTX.adb, lan=True, use_token=True)  # 0.0.0.0, link is protected by a random token
    else:
        exe = shutil.which("scrcpy")
        if not exe:
            cm.warn("scrcpy isn't installed.")
            cm.dim("Mint: sudo apt install scrcpy   |   Windows: scoop install scrcpy   |   Termux can't show it.")
            return
        cm.dim("Close the scrcpy window (or Ctrl+C) to come back.")
        subprocess.call([exe, "-s", CTX.adb.serial])


# ══════════════════════════════════════════════════════════
# 9. TWEAKS (with undo)
# ══════════════════════════════════════════════════════════
TWEAKS = [
    {"label": "Animation speed", "keys": [("global", "window_animation_scale"),
                                          ("global", "transition_animation_scale"),
                                          ("global", "animator_duration_scale")],
     "choices": [("Off (fastest)", "0"), ("0.5x (snappy)", "0.5"), ("1x (default)", "1"), ("1.5x", "1.5")]},
    {"label": "Screen timeout", "keys": [("system", "screen_off_timeout")],
     "choices": [("15 seconds", "15000"), ("30 seconds", "30000"), ("1 minute", "60000"),
                 ("2 minutes", "120000"), ("5 minutes", "300000"), ("10 minutes", "600000")]},
    {"label": "Notification badges on app icons", "keys": [("secure", "notification_badging")],
     "choices": [("On", "1"), ("Off", "0")]},
    {"label": "Font size", "keys": [("system", "font_scale")],
     "choices": [("Small (0.85)", "0.85"), ("Default (1.0)", "1.0"), ("Large (1.15)", "1.15"), ("Largest (1.3)", "1.3")]},
    {"label": "Stay awake while charging", "keys": [("global", "stay_on_while_plugged_in")],
     "choices": [("Off", "0"), ("On - AC + USB", "3"), ("On - AC, USB and wireless", "7")]},
    {"label": "Show touches on screen", "keys": [("system", "show_touches")],
     "choices": [("Off", "0"), ("On", "1")]},
    {"label": "Display size (DPI)", "special": "density"},
]


def undo_path():
    return os.path.join(data_dir(), "undo_tweaks.json")


def push_undo(entry):
    stack = cm.load_json(undo_path(), [])
    stack.append(entry)
    cm.save_json(undo_path(), stack[-30:])


def current_value(tweak):
    if tweak.get("special") == "density":
        phys, over = CTX.adb.density()
        return f"{over or phys or '?'} (physical {phys or '?'})"
    ns, key = tweak["keys"][0]
    value = CTX.adb.settings_get(ns, key)
    return "(default)" if value in ("", "null") else value


def apply_tweak(tweak):
    if tweak.get("special") == "density":
        phys, over = CTX.adb.density()
        cm.info(f"Physical density {phys}, current {over or phys}.")
        val = cm.ask("New DPI number (e.g. 420), or 'reset'", "reset")
        if not val:
            return
        if val != "reset" and not (val.isdigit() and 120 <= int(val) <= 800):
            cm.warn("Use a number between 120 and 800, or 'reset'.")
            return
        rc, out, err = CTX.adb.shell("wm", "density", val)
        if rc == 0:
            push_undo({"serial": CTX.adb.serial, "label": tweak["label"],
                       "changes": [{"special": "density", "old": over or "reset"}], "ts": cm.now()})
            cm.ok("Applied. Undo it from this menu.")
        else:
            cm.err(err or out)
        return
    i = cm.choose(tweak["label"] + f"   (now: {current_value(tweak)})",
                  [c[0] for c in tweak["choices"]], default=None)
    if i is None:
        return
    value = tweak["choices"][i][1]
    changes = []
    for ns, key in tweak["keys"]:
        changes.append({"ns": ns, "key": key, "old": CTX.adb.settings_get(ns, key)})
        good, msg = CTX.adb.settings_put(ns, key, value)
        if not good:
            cm.err(f"{key}: {msg}")
            return
    push_undo({"serial": CTX.adb.serial, "label": tweak["label"], "changes": changes, "ts": cm.now()})
    CTX.log.add(serial=CTX.adb.serial, action="tweak", pkg=None, ok=True, detail=f"{tweak['label']} -> {value}")
    cm.ok(f"{tweak['label']} set to {tweak['choices'][i][0]}. (Some apps need a restart to notice.)")


def undo_last_tweak():
    stack = cm.load_json(undo_path(), [])
    mine = [e for e in stack if e.get("serial") == CTX.adb.serial]
    if not mine:
        cm.warn("Nothing to undo on this device.")
        return
    entry = mine[-1]
    cm.info(f"Undoing: {entry['label']}  ({entry['ts']})")
    for c in entry["changes"]:
        if c.get("special") == "density":
            CTX.adb.shell("wm", "density", c["old"])
        elif c["old"] in ("", "null"):
            CTX.adb.settings_delete(c["ns"], c["key"])
        else:
            CTX.adb.settings_put(c["ns"], c["key"], c["old"])
    stack.remove(entry)
    cm.save_json(undo_path(), stack)
    cm.ok("Restored the previous value.")


@needs_device
def m_tweaks():
    while True:
        cm.section("Settings tweaks")
        labels = [f"{t['label']}   {cm.DIM}now: {current_value(t)}{cm.R}" for t in TWEAKS]
        labels.append(f"{cm.YLW}Undo the last tweak{cm.R}")
        pick = cm.choose("Change what?", labels, default=None)
        if pick is None:
            return
        if pick == len(TWEAKS):
            undo_last_tweak()
        else:
            apply_tweak(TWEAKS[pick])


# ══════════════════════════════════════════════════════════
# 10. BACKUP / FREEZE
# ══════════════════════════════════════════════════════════
def backup_folders():
    root = sub_dir("backup_dir", "backups")
    folders = [os.path.join(root, d) for d in os.listdir(root) if os.path.isdir(os.path.join(root, d))]
    return sorted(folders, reverse=True)


def do_backup():
    cm.info("Collecting settings, package lists and device info ...")
    summary = CTX.adb.backup(sub_dir("backup_dir", "backups"))
    CTX.cfg["last_backup"] = cm.now()
    save_cfg()
    cm.ok(f"Backup saved: {summary['folder']}")
    cm.dim(", ".join(summary["files"]))
    if summary["launcher"]:
        cm.ok("Home-screen layout exported too (launcher_layout.txt).")
    else:
        cm.warn("Home-screen layout can't be read without root on this phone. Use the phone's own")
        cm.dim("backup (HiOS: Settings > System > Backup) and/or screenshot each home page.")


def restore_settings():
    folders = backup_folders()
    if not folders:
        cm.warn("No backups yet.")
        return
    i = cm.choose("Restore from which backup?", [os.path.basename(f) for f in folders[:15]], default=1)
    if i is None:
        return
    folder = folders[i]
    j = cm.choose("Which settings table?", ["system  (safe, most tweaks)", "secure", "global"], default=1)
    if j is None:
        return
    ns = ["system", "secure", "global"][j]
    changes = core.settings_diff(CTX.adb, ns, os.path.join(folder, f"settings_{ns}.txt"))
    if not changes:
        cm.ok("Nothing differs - the phone already matches that backup.")
        return
    shown = changes[:40]
    for n, c in enumerate(shown, 1):
        print(f"  {cm.CYN}{n:>3}{cm.R}  {c['key']}:  now {cm.YLW}{c['now']}{cm.R}  ->  backup {cm.GRN}{c['backup']}{cm.R}")
    if len(changes) > len(shown):
        cm.dim(f"... and {len(changes) - len(shown)} more (use 'all' to apply every difference)")
    sel = cm.ask("Which to restore? (numbers like 1,3,5-8 / all / blank = cancel)")
    if not sel:
        return
    if sel.lower() == "all":
        picked = changes
    else:
        picked = parse_numbers(sel, shown)
    if not picked:
        cm.warn("Couldn't read that selection.")
        return
    if ns != "system" and not cm.confirm_typed(f"Writing {len(picked)} '{ns}' settings can change phone behaviour."):
        return
    good = 0
    for c in picked:
        ok, msg = CTX.adb.settings_put(ns, c["key"], c["backup"])
        good += ok
        if not ok:
            cm.err(f"{c['key']}: {msg}")
    CTX.log.add(serial=CTX.adb.serial, action="settings_restore", pkg=None, ok=good == len(picked),
                detail=f"{good}/{len(picked)} {ns} keys from {os.path.basename(folder)}")
    cm.ok(f"Restored {good}/{len(picked)} settings.")


def undo_debloat():
    pkgs = CTX.log.undoable(CTX.adb.serial)
    if not pkgs:
        cm.ok("Nothing to undo - no removed/disabled apps in the log for this device.")
        return
    state = get_state()
    rows = [r for r in make_rows(pkgs, state) if r["status"] in ("disabled", "removed")]
    if not rows:
        cm.ok("Everything in the log is already back.")
        return
    print_rows(rows)
    if cm.confirm(f"Restore all {len(rows)} of these?", True):
        do_actions("restore", rows)


def export_report():
    report = CTX.log.report(CTX.info.get("brand", ""), CTX.info.get("android", ""))
    path = os.path.join(data_dir(), "scan_report.json")
    cm.save_json(path, report)
    cm.ok(f"Saved {len(report['results'])} results to {path}")
    cm.dim("Anonymous: no serial, IP or account. Nothing was sent anywhere - share it yourself if you want.")


@needs_device
def m_backup():
    while True:
        cm.section("Backup / freeze")
        cm.dim(f"Last backup: {cm.age_text(CTX.cfg.get('last_backup', '')) or 'never'}")
        pick = cm.choose("Backup", ["Create a backup now (settings + app lists + device info)",
                                    "Restore settings from a backup (pick what to apply)",
                                    "Undo debloat (bring back everything I removed or disabled)",
                                    "Export an anonymised report of my debloat results",
                                    "Show where backups are stored"], default=1)
        if pick is None:
            return
        [do_backup, restore_settings, undo_debloat, export_report,
         lambda: cm.info(sub_dir("backup_dir", "backups"))][pick]()
        cm.pause()


# ══════════════════════════════════════════════════════════
# 11. LOGS   12. CUSTOM   13. DIAGNOSTICS   14. SETTINGS
# ══════════════════════════════════════════════════════════
@needs_device
def m_logs():
    pick = cm.choose("Logs", ["Live log (Ctrl+C to stop)", "Last N lines", "Crash log only", "Clear the log buffer"],
                     default=1)
    if pick is None:
        return
    if pick == 3:
        CTX.adb.run("logcat", "-c")
        cm.ok("Cleared.")
        return
    flt = (cm.ask("Only lines containing (blank = everything)") or "").lower()
    if pick == 0:
        proc = subprocess.Popen(CTX.adb.base() + ["logcat", "-v", "time"], stdout=subprocess.PIPE,
                                text=True, errors="replace")
        try:
            for line in proc.stdout:
                if not flt or flt in line.lower():
                    print(line.rstrip())
        except KeyboardInterrupt:
            pass
        finally:
            proc.terminate()
        return
    args = ["logcat", "-d", "-v", "time"] + (["-b", "crash"] if pick == 2 else [])
    rc, out, err = CTX.adb.run(*args, timeout=60)
    lines = [ln for ln in out.splitlines() if not flt or flt in ln.lower()]
    n = int(CTX.cfg["logcat_lines"]) if str(CTX.cfg["logcat_lines"]).isdigit() else 200
    print("\n".join(lines[-n:]) or "(no matching lines)")


@needs_device
def m_custom():
    try:
        import readline  # noqa: F401  (gives you up-arrow history where available)
    except ImportError:
        pass
    cm.section("Custom adb command")
    cm.dim("Type a phone shell command (e.g.  getprop ro.product.model).")
    cm.dim("Start with 'adb ' to run a raw adb command (e.g.  adb devices).  Blank line = back.")
    import shlex
    while True:
        line = input(f"  {cm.CYN}adb>{cm.R} ").strip()
        if not line:
            return
        if line.startswith("adb "):
            rc, out, err = CTX.adb.run_global(*shlex.split(line[4:]), timeout=120)
        else:
            rc, out, err = CTX.adb.shell_raw(line, timeout=120)
        if out:
            print(out)
        if err:
            print(f"{cm.YLW}{err}{cm.R}")
        cm.dim(f"exit code {rc}")


@needs_device
def m_diag():
    cm.info("Collecting a diagnostic report ...")
    adb = CTX.adb
    parts = [f"ADBTool {VERSION}  {cm.now()}", f"python {sys.version.split()[0]}  on {sys.platform}", adb.version(),
             "", "== devices ==", adb.run_global("devices", "-l")[1], "", "== device ==",
             "\n".join(f"{k}: {v}" for k, v in adb.info().items() if not k.startswith("_"))]
    for title, cmd in (("battery", "dumpsys battery"), ("storage", "df -h /data"),
                       ("wifi/ip", "ip -f inet addr"), ("notifications", "dumpsys notification --noredact | head -60")):
        parts += ["", f"== {title} ==", adb.shell_raw(cmd, timeout=60)[1]]
    st = get_state()
    parts += ["", "== packages ==", f"total {len(st.universe)}, present {len(st.present)}, disabled {len(st.disabled)}, "
              f"user-installed {len(st.third)}", "", "== last 20 actions =="]
    parts += [str(r) for r in CTX.log.all()[-20:]]
    path = os.path.join(data_dir(), f"diag_{cm.stamp()}.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(parts) + "\n")
    cm.ok(f"Saved {path}")
    cm.dim("No serial redaction here - glance over it before sharing.")


def m_settings():
    while True:
        cm.section("ADBTool settings")
        for n, (key, desc, _kind) in enumerate(SETTING_META, 1):
            print(f"  {cm.CYN}{n:>2}{cm.R}  {desc:<62} {cm.GRN}{CTX.cfg.get(key) or '(auto)'}{cm.R}")
        print(f"  {cm.CYN}{len(SETTING_META) + 1:>2}{cm.R}  Run the setup questions again")
        print(f"  {cm.CYN}{len(SETTING_META) + 2:>2}{cm.R}  Forget saved devices / wireless addresses")
        raw = cm.ask("Change which? (blank = back)")
        if not raw:
            return
        if not raw.isdigit() or not 1 <= int(raw) <= len(SETTING_META) + 2:
            cm.warn("Invalid choice.")
            continue
        n = int(raw)
        if n == len(SETTING_META) + 1:
            wizard()
            continue
        if n == len(SETTING_META) + 2:
            CTX.cfg["devices"], CTX.cfg["wireless_saved"], CTX.cfg["last_serial"] = {}, [], ""
            save_cfg()
            cm.ok("Forgotten.")
            continue
        key, desc, kind = SETTING_META[n - 1]
        val = cm.ask(desc, CTX.cfg.get(key) or "")
        if val is None:
            continue
        if kind == "yn":
            val = yn(val)
        elif kind == "int" and not val.isdigit():
            cm.warn("Numbers only.")
            continue
        CTX.cfg[key] = val
        save_cfg()
        if key == "colour":
            apply_colour()
        if key == "show_commands":
            CTX.adb.echo = val == "yes"
        cm.ok("Saved.")


# ══════════════════════════════════════════════════════════
# MAIN MENU (a list of (label, function); "--" rows are captions)
# ══════════════════════════════════════════════════════════
MENU = [
    ("--", "CONNECTION"),
    ("Devices & connect", m_devices),
    ("Wireless: pair / connect / USB to Wi-Fi", m_wireless),
    ("--", "DEVICE & APPS"),
    ("Device info (and reboot)", m_info),
    ("Debloat - curated list with risk levels", m_debloat),
    ("App manager - search any app", m_appmgr),
    ("APK - install / extract", m_apk),
    ("--", "FILES & SCREEN"),
    ("Files - browse / pull / push", m_files),
    ("Screenshot / record / mirror", m_screen),
    ("--", "TWEAKS & SAFETY"),
    ("Settings tweaks (with undo)", m_tweaks),
    ("Backup / freeze / restore / undo debloat", m_backup),
    ("--", "TOOLS"),
    ("Logs (logcat)", m_logs),
    ("Custom adb command", m_custom),
    ("Diagnostic report (attach this when asking for help)", m_diag),
    ("ADBTool settings", m_settings),
]


def numbered_menu():
    return [item for item in MENU if item[0] != "--"]


def main():
    args = sys.argv[1:]
    CTX.cfg, found = load_cfg()
    apply_colour()
    interactive = sys.stdin.isatty()
    if "--setup" in args or (not found and interactive and "--yes" not in args):
        wizard()

    path = core.find_adb(CTX.cfg["adb_path"])
    if not path:
        cm.err("adb not found.")
        for line in core.install_help():
            cm.info(line)
        sys.exit(1)
    CTX.adb = core.Adb(path, echo=CTX.cfg["show_commands"] == "yes")
    try:
        CTX.db = core.AppDB(DB_PATH, os.path.join(data_dir(), "user_rules.json"))
    except core.AdbError as e:
        cm.err(str(e))
        sys.exit(1)
    CTX.log = core.ActionLog(os.path.join(data_dir(), "actions.jsonl"))

    if "--serial" in args and args.index("--serial") + 1 < len(args):
        CTX.cfg["last_serial"] = args[args.index("--serial") + 1]
    select_device(interactive=interactive, quiet=True)

    items = numbered_menu()
    while True:
        cm.clear() if interactive else None
        cm.banner(f"ADBTool v{VERSION} - adb toolkit")
        print(f"  {status_line()}\n")
        n = 0
        for label, fn in MENU:
            if label == "--":
                print(f"  {cm.BLU}{fn}{cm.R}")
                continue
            n += 1
            print(f"  {cm.CYN}{n:>2}{cm.R}  {label}")
        print(f"  {cm.CYN} 0{cm.R}  Quit\n")
        val = cm.ask("Choose")
        if val == "0" or val is None and not interactive:
            break
        if val is None:
            continue
        if val.isdigit() and 1 <= int(val) <= len(items):
            try:
                items[int(val) - 1][1]()
            except KeyboardInterrupt:
                cm.warn("Cancelled.")
            except core.AdbError as e:
                cm.err(str(e))
            cm.pause("Press Enter to return to the menu...")
        else:
            cm.warn("Invalid choice.")
    print(f"\n  {cm.GRN}Catch you later!{cm.R}\n")


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        print(f"\n\n  {cm.GRN}Catch you later!{cm.R}\n")
