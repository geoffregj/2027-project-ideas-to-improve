#!/usr/bin/env python3
"""
adbcore.py - the engine behind adbtool.py (no menus in here, so a web UI or the
future "hub" can reuse it).

  Adb          one wrapper for every adb call. ALWAYS passes -s <serial>, so two
               devices (USB + wireless) never confuse it.
  PackageState one batched snapshot of the phone's packages (sets, not substring
               checks - fixes the old "package:com.x" matching "package:com.x.y" bug).
  AppDB        apps_db.json + your own rules -> risk level for any package.
  Debloater    uninstall / disable / restore with the safety rules ENFORCED HERE
               (protected apps refused, caution/unknown need confirmed=True), so no
               front end can skip them.
  ActionLog    JSON-lines history of everything done (powers undo + reports).
"""

import json
import os
import re
import shlex
import shutil
import subprocess

import common as cm

SYSTEM_PROTECTED_MSG = (
    "Android itself is refusing this change (system-protected package). It can't be "
    "removed or disabled without root. Safe to leave alone."
)

LAUNCHER_URIS = [
    "content://com.transsion.hilauncher.settings/favorites",
    "content://com.android.launcher3.settings/favorites",
    "content://com.android.launcher.settings/favorites",
    "content://com.miui.home.launcher.settings/favorites",
]

# Settings keys that must never be pushed back from a backup (they would break
# provisioning, debugging access or identity).
RESTORE_BLOCKLIST = {
    "adb_enabled", "development_settings_enabled", "device_provisioned", "user_setup_complete",
    "android_id", "bluetooth_address", "bluetooth_name", "adb_wifi_enabled", "boot_count",
    "install_non_market_apps", "lock_screen_owner_info", "device_name",
}


class AdbError(Exception):
    pass


def find_adb(configured=""):
    if configured:
        path = os.path.expanduser(configured)
        if os.path.isfile(path):
            return path
    return shutil.which("adb")


def install_help():
    """Lines telling the user how to get adb on this OS (it ships without Android Studio)."""
    import platform
    system = platform.system()
    if cm.is_termux():
        return ["Termux detected. Install adb with:   pkg install android-tools"]
    if system == "Linux":
        if shutil.which("apt"):
            return ["Linux Mint / Ubuntu / Debian:   sudo apt update && sudo apt install adb"]
        if shutil.which("dnf"):
            return ["Fedora:   sudo dnf install android-tools"]
        if shutil.which("pacman"):
            return ["Arch:   sudo pacman -S android-tools"]
    if system == "Darwin":
        return ["macOS:   brew install android-platform-tools"]
    if system == "Windows":
        return ["Windows: download 'platform-tools' (a small zip, no Android Studio needed):",
                "https://developer.android.com/tools/releases/platform-tools",
                "Unzip it somewhere permanent and add that folder to your PATH."]
    return ["Download platform-tools: https://developer.android.com/tools/releases/platform-tools"]


# ══════════════════════════════════════════════════════════
# THE ADB WRAPPER
# ══════════════════════════════════════════════════════════
class Adb:
    def __init__(self, adb_path="adb", serial=None, echo=False):
        self.adb = adb_path or "adb"
        self.serial = serial
        self.echo = echo

    # ---- low level -------------------------------------------------
    def base(self):
        cmd = [self.adb]
        if self.serial:
            cmd += ["-s", self.serial]
        return cmd

    def _exec(self, cmd, timeout):
        if self.echo:
            cm.show_cmd(cmd)
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout)
        except subprocess.TimeoutExpired:
            return 124, "", f"timed out after {timeout}s"
        except FileNotFoundError:
            raise AdbError(f"adb not found at '{self.adb}'")
        return p.returncode, p.stdout.replace("\r\n", "\n").rstrip(), p.stderr.replace("\r\n", "\n").rstrip()

    def run(self, *args, timeout=60):
        """adb -s <serial> <args...>  ->  (returncode, stdout, stderr)"""
        return self._exec(self.base() + [str(a) for a in args], timeout)

    def run_global(self, *args, timeout=30):
        """adb <args...> without -s (devices, pair, connect...)."""
        return self._exec([self.adb] + [str(a) for a in args], timeout)

    def shell(self, *args, timeout=60):
        """adb shell <args...>; every argument is shell-quoted so spaces are safe."""
        return self.run("shell", " ".join(shlex.quote(str(a)) for a in args), timeout=timeout)

    def shell_raw(self, command, timeout=60):
        """adb shell '<command>' exactly as typed (pipes, globs and && allowed)."""
        return self.run("shell", command, timeout=timeout)

    def stream(self, *args):
        """Run with output shown live in the terminal (push/pull/install progress)."""
        cmd = self.base() + [str(a) for a in args]
        if self.echo:
            cm.show_cmd(cmd)
        try:
            return subprocess.call(cmd)
        except FileNotFoundError:
            raise AdbError(f"adb not found at '{self.adb}'")

    # ---- devices & connection -------------------------------------
    def version(self):
        rc, out, _ = self.run_global("version", timeout=10)
        return out.splitlines()[0] if out else "unknown"

    def list_devices(self):
        rc, out, err = self.run_global("devices", "-l", timeout=20)
        devices = []
        for line in out.splitlines():
            if not line.strip() or line.startswith(("List of", "*")):
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            extra = dict(p.split(":", 1) for p in parts[2:] if ":" in p)
            devices.append({"serial": parts[0], "state": parts[1],
                            "model": extra.get("model", "").replace("_", " "),
                            "product": extra.get("product", ""),
                            "wireless": ":" in parts[0] or "_adb-tls" in parts[0]})
        return devices

    def pair(self, hostport, code):
        rc, out, err = self.run_global("pair", hostport, code, timeout=40)
        text = (out + " " + err).strip()
        return ("Successfully paired" in text), text

    def connect(self, hostport):
        rc, out, err = self.run_global("connect", hostport, timeout=25)
        text = (out + " " + err).strip()
        good = ("connected to" in text.lower()) and not any(
            w in text.lower() for w in ("cannot", "failed", "refused", "unable"))
        return good, text

    def disconnect(self, hostport=None):
        args = ["disconnect"] + ([hostport] if hostport else [])
        rc, out, err = self.run_global(*args, timeout=15)
        return (out + " " + err).strip()

    def tcpip(self, port=5555):
        rc, out, err = self.run("tcpip", port, timeout=20)
        return rc == 0, (out + " " + err).strip()

    def state(self):
        rc, out, _ = self.run("get-state", timeout=10)
        return out.strip() if rc == 0 else "offline"

    # ---- device information ---------------------------------------
    @staticmethod
    def parse_props(text):
        props = {}
        for line in text.splitlines():
            m = re.match(r"^\[(.+?)\]: \[(.*)\]$", line.strip())
            if m:
                props[m.group(1)] = m.group(2)
        return props

    def props(self):
        rc, out, _ = self.shell("getprop")
        return self.parse_props(out)

    def device_ip(self):
        rc, out, _ = self.shell_raw("ip -f inet addr show wlan0")
        m = re.search(r"inet (\d+\.\d+\.\d+\.\d+)/", out)
        if m:
            return m.group(1)
        rc, out, _ = self.shell_raw("ip -f inet addr")
        for ip in re.findall(r"inet (\d+\.\d+\.\d+\.\d+)/", out):
            if not ip.startswith("127."):
                return ip
        return ""

    def info(self, with_props=False):
        props = self.props()
        d = {
            "serial": self.serial or "",
            "brand": props.get("ro.product.brand", ""),
            "manufacturer": props.get("ro.product.manufacturer", ""),
            "model": props.get("ro.product.model", ""),
            "android": props.get("ro.build.version.release", ""),
            "sdk": props.get("ro.build.version.sdk", ""),
            "build": props.get("ro.build.display.id", ""),
            "patch": props.get("ro.build.version.security_patch", ""),
            "battery": None, "charging": "", "storage_total": 0, "storage_free": 0, "ip": "",
        }
        rc, out, _ = self.shell("dumpsys", "battery")
        m = re.search(r"level: (\d+)", out)
        if m:
            d["battery"] = int(m.group(1))
        m = re.search(r"status: (\d+)", out)
        if m:
            d["charging"] = {"2": "charging", "3": "discharging", "4": "not charging",
                             "5": "full"}.get(m.group(1), "")
        rc, out, _ = self.shell("df", "-k", "/data")
        lines = [ln.split() for ln in out.splitlines() if ln.strip()]
        if len(lines) >= 2 and len(lines[-1]) >= 4:
            try:
                d["storage_total"] = int(lines[-1][1]) * 1024
                d["storage_free"] = int(lines[-1][3]) * 1024
            except ValueError:
                pass
        d["ip"] = self.device_ip()
        if with_props:
            d["_props"] = props
        return d

    # ---- packages --------------------------------------------------
    @staticmethod
    def _pkgset(out):
        return {ln[8:].strip() for ln in out.splitlines() if ln.startswith("package:")}

    def package_state(self):
        """5 batched queries instead of 2 per app."""
        def q(*flags):
            rc, out, _ = self.shell("pm", "list", "packages", *flags, timeout=90)
            return self._pkgset(out)
        return PackageState(universe=q("-u"), present=q("--user", "0"), disabled=q("-d"),
                            system=q("-s"), third=q("-3"))

    def uninstall(self, pkg):
        rc, out, err = self.shell("pm", "uninstall", "--user", "0", pkg)
        text = out + " " + err
        if "Success" in out:
            return True, "Uninstalled for user 0 (restorable)."
        if "DELETE_FAILED_INTERNAL_ERROR" in text:
            return False, SYSTEM_PROTECTED_MSG
        return False, text.strip() or "failed"

    def disable(self, pkg):
        rc, out, err = self.shell("pm", "disable-user", "--user", "0", pkg)
        text = out + " " + err
        if "new state" in out:
            return True, "Disabled (restorable)."
        if "protected package" in text.lower() or "securityexception" in text.lower():
            return False, SYSTEM_PROTECTED_MSG
        return False, text.strip() or "failed"

    def restore(self, pkg):
        """Re-enable if it was only disabled; otherwise bring it back with install-existing."""
        rc, out, err = self.shell("pm", "enable", "--user", "0", pkg)
        if "new state: enabled" in out:
            return True, "Enabled."
        rc, out, err = self.shell("cmd", "package", "install-existing", pkg)
        if "installed for user" in out:
            return True, "Reinstalled for user 0."
        return False, (out + " " + err).strip() or "failed"

    def force_stop(self, pkg):
        rc, out, err = self.shell("am", "force-stop", pkg)
        return rc == 0, (out + " " + err).strip() or "Stopped."

    def clear_data(self, pkg):
        rc, out, err = self.shell("pm", "clear", pkg)
        return ("Success" in out), (out + " " + err).strip()

    def install_apk(self, path):
        return self.stream("install", "-r", path)

    def apk_paths(self, pkg):
        rc, out, _ = self.shell("pm", "path", pkg)
        return [ln[8:].strip() for ln in out.splitlines() if ln.startswith("package:")]

    def pull_apk(self, pkg, dest_dir):
        """Pull every split of an app's APK into dest_dir/<pkg>/. Returns file list."""
        target = os.path.join(dest_dir, pkg)
        os.makedirs(target, exist_ok=True)
        got = []
        for remote in self.apk_paths(pkg):
            rc, out, err = self.run("pull", remote, target, timeout=300)
            if rc == 0:
                got.append(os.path.join(target, os.path.basename(remote)))
        return got

    def details(self, pkg):
        rc, out, _ = self.shell("dumpsys", "package", pkg, timeout=60)
        d = {"pkg": pkg}

        def grab(pattern, key):
            m = re.search(pattern, out)
            if m:
                d[key] = m.group(1).strip()

        grab(r"versionName=(\S+)", "version")
        grab(r"versionCode=(\d+)", "version_code")
        grab(r"firstInstallTime=([^\n]+)", "first_install")
        grab(r"lastUpdateTime=([^\n]+)", "last_update")
        grab(r"codePath=(\S+)", "code_path")
        grab(r"targetSdk=(\d+)", "target_sdk")
        flags = re.search(r"pkgFlags=\[([^\]]*)\]", out)
        d["system_app"] = bool(flags and "SYSTEM" in flags.group(1))
        if d.get("code_path"):
            rc, size_out, _ = self.shell("du", "-sh", d["code_path"])
            if size_out.split():
                d["size"] = size_out.split()[0]
        return d

    def foreground(self):
        """Package currently on screen (open the app on the phone first). Returns (pkg, raw)."""
        raw = ""
        for command in ("dumpsys window | grep -E 'mCurrentFocus|mFocusedApp'",
                        "dumpsys activity activities | grep -E 'topResumedActivity|ResumedActivity'"):
            rc, out, _ = self.shell_raw(command, timeout=30)
            if out.strip():
                raw = out.strip().splitlines()[0].strip()
                m = re.search(r"([a-zA-Z][\w]*(?:\.[a-zA-Z_][\w]*)+)/", raw)
                if m:
                    return m.group(1), raw
        return None, raw or "Could not read what is on screen - is the display on and unlocked?"

    def open_app(self, pkg):
        """Launch an app so you can SEE what it is before touching it."""
        rc, out, _ = self.shell("cmd", "package", "resolve-activity", "--brief", pkg)
        for line in out.splitlines():
            line = line.strip()
            low = line.lower()
            if "/" in line and not low.startswith("no activity") and "resolveractivity" not in low \
                    and "chooseractivity" not in low:
                rc, o2, e2 = self.shell("am", "start", "-n", line)
                combined = (o2 + " " + e2).lower()
                fatal = any(m in combined for m in ("does not exist", "error type 3", "securityexception",
                                                    "permission denial", "unable to resolve"))
                if "starting: intent" in combined and not fatal:
                    return True, f"Launched {line}"
                break
        rc, o2, e2 = self.shell("monkey", "-p", pkg, "-c", "android.intent.category.LAUNCHER", "1")
        if "Events injected: 1" in o2:
            return True, "Launched."
        if "no activities found" in (o2 + e2).lower():
            return False, ("No visible screen - this is a background/system component. "
                           "You can still disable it without previewing.")
        return False, (o2 + " " + e2).strip() or "could not open"

    # ---- settings --------------------------------------------------
    def settings_get(self, ns, key):
        rc, out, _ = self.shell("settings", "get", ns, key)
        return out.strip()

    def settings_put(self, ns, key, value):
        rc, out, err = self.shell("settings", "put", ns, key, value)
        return rc == 0 and "exception" not in (out + err).lower(), (out + " " + err).strip()

    def settings_delete(self, ns, key):
        rc, out, err = self.shell("settings", "delete", ns, key)
        return rc == 0, (out + " " + err).strip()

    def settings_list(self, ns):
        rc, out, _ = self.shell("settings", "list", ns, timeout=60)
        d = {}
        for line in out.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                d[k] = v
        return d

    def density(self):
        rc, out, _ = self.shell("wm", "density")
        phys = re.search(r"Physical density: (\d+)", out)
        over = re.search(r"Override density: (\d+)", out)
        return (phys.group(1) if phys else ""), (over.group(1) if over else "")

    # ---- screen ----------------------------------------------------
    def screenshot(self, dest):
        cmd = self.base() + ["exec-out", "screencap", "-p"]
        if self.echo:
            cm.show_cmd(cmd)
        with open(dest, "wb") as f:
            p = subprocess.run(cmd, stdout=f, stderr=subprocess.PIPE, timeout=40)
        good = p.returncode == 0 and os.path.getsize(dest) > 1000
        if not good and os.path.exists(dest):
            os.remove(dest)
        return good

    def record(self, dest, seconds):
        remote = "/sdcard/_adbtool_rec.mp4"
        rc, out, err = self.run("shell", f"screenrecord --time-limit {int(seconds)} {remote}",
                                timeout=int(seconds) + 40)
        if rc != 0:
            return False, (out + " " + err).strip()
        rc, out, err = self.run("pull", remote, dest, timeout=300)
        self.shell("rm", "-f", remote)
        return rc == 0 and os.path.exists(dest), (out + " " + err).strip()

    # ---- backup ----------------------------------------------------
    def backup(self, root):
        """'pip freeze' for the phone: settings, package lists, props, launcher (if readable)."""
        info = self.info(with_props=True)
        props = info.pop("_props")
        label = (info["model"] or "phone").replace(" ", "_")
        folder = os.path.join(root, f"{label}_{cm.stamp()}")
        os.makedirs(folder, exist_ok=True)
        summary = {"folder": folder, "files": [], "launcher": False}

        def write(name, text):
            with open(os.path.join(folder, name), "w", encoding="utf-8") as f:
                f.write(text if text.endswith("\n") else text + "\n")
            summary["files"].append(name)

        cm.save_json(os.path.join(folder, "device.json"), info)
        summary["files"].append("device.json")
        write("getprop.txt", "\n".join(f"[{k}]: [{v}]" for k, v in sorted(props.items())))
        for ns in ("system", "secure", "global"):
            data = self.settings_list(ns)
            write(f"settings_{ns}.txt", "\n".join(f"{k}={v}" for k, v in sorted(data.items())))
        state = self.package_state()
        write("packages_all.txt", "\n".join(sorted(state.universe)))
        write("packages_user_apps.txt", "\n".join(sorted(state.third)))
        write("packages_disabled.txt", "\n".join(sorted(state.disabled)))
        write("packages_removed.txt", "\n".join(sorted(state.universe - state.present)))
        for uri in LAUNCHER_URIS:
            rc, out, _ = self.shell("content", "query", "--uri", uri, timeout=40)
            if rc == 0 and "Row:" in out:
                write("launcher_layout.txt", out)
                summary["launcher"] = True
                break
        return summary


class PackageState:
    def __init__(self, universe, present, disabled, system, third):
        self.universe, self.present, self.disabled = universe, present, disabled
        self.system, self.third = system, third

    def status(self, pkg):
        if pkg in self.disabled:
            return "disabled"
        if pkg in self.present:
            return "installed"
        if pkg in self.universe:
            return "removed"
        return "absent"


def read_settings_file(path):
    d = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                if "=" in line:
                    k, v = line.rstrip("\n").split("=", 1)
                    d[k] = v
    except OSError:
        pass
    return d


def settings_diff(adb, ns, backup_file):
    """Keys whose value differs between the backup and the phone right now."""
    old = read_settings_file(backup_file)
    now = adb.settings_list(ns)
    changes = []
    for key, value in sorted(old.items()):
        if key in RESTORE_BLOCKLIST:
            continue
        if now.get(key) != value:
            changes.append({"key": key, "backup": value, "now": now.get(key)})
    return changes


# ══════════════════════════════════════════════════════════
# THE SAFETY ENGINE
# ══════════════════════════════════════════════════════════
class AppDB:
    def __init__(self, path, user_rules_path=None):
        raw = cm.load_json(path, None)
        if raw is None:
            raise AdbError(f"Can't read the package database: {path}")
        self.categories = raw.get("categories", {})
        self.prefixes = tuple(raw.get("protected_prefixes", []))
        self.exact = set(raw.get("protected_exact", []))
        self.hints = tuple(h.lower() for h in raw.get("protected_hints", ["launcher"]))
        self.groups = raw.get("brand_groups", {})
        self.overrides = raw.get("brand_overrides", {})
        self.index = {pkg: (cat, meta) for cat, apps in self.categories.items()
                      for pkg, meta in apps.items()}
        self.user_path = user_rules_path
        self.user_rules = cm.load_json(user_rules_path, {}) if user_rules_path else {}

    def groups_for(self, brand, manufacturer):
        keys = {(brand or "").lower(), (manufacturer or "").lower()}
        return [g for g, members in self.groups.items() if keys & {m.lower() for m in members}]

    def lookup(self, pkg, groups=()):
        """-> (risk, note, category_or_None, curated_bool)"""
        for g in groups:
            rule = self.overrides.get(g, {}).get(pkg)
            if rule:
                return rule["risk"], rule["note"], "Device-specific rule", True
        if pkg in self.index:
            cat, meta = self.index[pkg]
            return meta["risk"], meta["note"], cat, True
        if pkg in self.user_rules:
            rule = self.user_rules[pkg]
            return rule.get("risk", "unknown"), rule.get("note", "Your own rule"), "Your rules", True
        if pkg in self.exact or pkg.startswith(self.prefixes):
            return ("protected", "Core Android/Google/vendor-radio package - auto-protected "
                    "(not in the database).", None, False)
        if any(h in pkg.lower() for h in self.hints):
            return ("protected", "Name suggests a home-screen launcher - auto-protected.", None, False)
        return ("unknown", "Not in the database. Use 'open' or 'details' to find out what it is "
                "before touching it.", None, False)

    def set_user_rule(self, pkg, risk, note="Your own rule"):
        """Only affects packages that are NOT curated (curated + device rules always win)."""
        self.user_rules[pkg] = {"risk": risk, "note": note}
        if self.user_path:
            cm.save_json(self.user_path, self.user_rules)


class ActionLog:
    """JSON-lines history: one line per action. Powers undo, reports and diagnostics."""

    def __init__(self, path):
        self.path = path

    def add(self, **fields):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": cm.now(), **fields}, ensure_ascii=False) + "\n")

    def all(self):
        rows = []
        try:
            with open(self.path, encoding="utf-8") as f:
                for line in f:
                    try:
                        rows.append(json.loads(line))
                    except ValueError:
                        continue
        except OSError:
            pass
        return rows

    def undoable(self, serial):
        """Packages whose LAST successful action on this device was uninstall/disable."""
        last = {}
        for r in self.all():
            if r.get("serial") != serial or not r.get("ok"):
                continue
            if r.get("action") in ("uninstall", "disable", "restore"):
                last[r["pkg"]] = r["action"]
        return sorted(p for p, a in last.items() if a in ("uninstall", "disable"))

    def report(self, brand="", android=""):
        """Anonymised: package / action / result only. No serial, IP or account."""
        results = [{"pkg": r["pkg"], "action": r["action"], "result": "ok" if r.get("ok") else "failed",
                    "risk": r.get("risk"), "detail": (r.get("detail") or "")[:160]}
                   for r in self.all() if r.get("pkg") and r.get("action")]
        return {"tool": "adbtool", "device_brand": brand, "android_version": android, "results": results}


class Debloater:
    """Every uninstall/disable/clear goes through perform(), so the rules cannot be skipped."""

    NEEDS_CONFIRM = {"uninstall": ("caution", "unknown"), "disable": ("caution", "unknown"),
                     "clear": ("safe", "caution", "unknown")}

    def __init__(self, adb, db, log, groups=()):
        self.adb, self.db, self.log, self.groups = adb, db, log, tuple(groups)

    def risk(self, pkg):
        return self.db.lookup(pkg, self.groups)

    def perform(self, pkg, action, confirmed=False):
        risk, note, _cat, _cur = self.risk(pkg)
        if action in ("uninstall", "disable", "clear") and risk == "protected":
            return False, "PROTECTED - refusing to touch this app."
        if risk in self.NEEDS_CONFIRM.get(action, ()) and not confirmed:
            return False, f"{risk.upper()} - confirmation required."
        if action == "uninstall":
            ok, msg = self.adb.uninstall(pkg)
        elif action == "disable":
            ok, msg = self.adb.disable(pkg)
        elif action == "restore":
            ok, msg = self.adb.restore(pkg)
        elif action == "stop":
            ok, msg = self.adb.force_stop(pkg)
        elif action == "clear":
            ok, msg = self.adb.clear_data(pkg)
        else:
            return False, f"Unknown action: {action}"
        self.log.add(serial=self.adb.serial, pkg=pkg, action=action, ok=ok, risk=risk, detail=msg)
        return ok, msg
