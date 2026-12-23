#!/usr/bin/env python3
"""
pc_inventory.py - a "pip list / apt list" for your WHOLE Linux Mint machine.

Scans your system and writes one Markdown report (easy to read) and one JSON
file (easy to process later) containing:

  * system + hardware info (OS, kernel, CPU, RAM, GPU)
  * disk usage (filesystems, biggest folders, biggest files, caches)
  * every apt package (manual vs. auto, sizes, old kernels, PPAs/sources)
  * snap, flatpak, pipx, npm -g, cargo, gem, conda, pyenv, brew, docker, ollama,
    VS Code extensions ... whatever is installed
  * every Python interpreter + every package it can see (system, user, pyenv...)
  * every virtual environment on disk (venv / virtualenv / conda / pipx / poetry)
    with its Python version, size and package list
  * programming languages and dev tools with versions and locations
  * node_modules folders, /opt, ~/.local/bin, /usr/local/bin and similar

Usage:
    python3 pc_inventory.py                 # full scan, report goes to ~/pc_inventory/
    python3 pc_inventory.py --quick         # skip the slow disk-size scans
    python3 pc_inventory.py -o /some/dir    # choose the output folder
    python3 pc_inventory.py --scan /data    # also look for venvs in /data (repeatable)

Run it as your NORMAL user (no sudo). It only READS things; it never changes,
installs or deletes anything. Needs only Python 3.8+ (already on Linux Mint).
"""

from __future__ import annotations

import argparse
import datetime as dt
import glob
import json
import os
import platform
import pwd
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

# Clean environment for child processes: stable output, no colors, no pagers,
# and never let an *activated* virtualenv confuse the system-python scans.
ENV = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
ENV.update({"LC_ALL": "C.UTF-8", "LANG": "C.UTF-8", "PAGER": "cat", "NO_COLOR": "1"})
if ENV.get("VIRTUAL_ENV"):
    _venv_bin = os.path.join(ENV["VIRTUAL_ENV"], "bin")
    ENV["PATH"] = os.pathsep.join(p for p in ENV.get("PATH", "").split(os.pathsep) if p != _venv_bin)
    ENV.pop("VIRTUAL_ENV", None)

START = time.time()


def log(msg: str) -> None:
    print(f"[{time.time() - START:6.1f}s] {msg}", flush=True)


def run(cmd, timeout: int = 60):
    """Run a command safely. Returns (returncode, stdout, stderr). Never raises."""
    try:
        p = subprocess.run(
            cmd, capture_output=True, text=True, errors="replace",
            timeout=timeout, env=ENV, stdin=subprocess.DEVNULL,
        )
        return p.returncode, p.stdout, p.stderr
    except FileNotFoundError:
        return 127, "", "command not found"
    except subprocess.TimeoutExpired as e:
        def _s(x):
            return x.decode("utf-8", "replace") if isinstance(x, bytes) else (x or "")
        return 124, _s(e.stdout), "timed out"
    except Exception as e:  # noqa: BLE001
        return 1, "", f"{type(e).__name__}: {e}"


def have(cmd: str) -> bool:
    return shutil.which(cmd, path=ENV.get("PATH")) is not None


def human(n) -> str:
    if n is None:
        return "?"
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return str(n)


def dir_size(path) -> int:
    """Disk usage of a folder in bytes (like du). Skips symlinks, counts hardlinks once."""
    total, seen, stack = 0, set(), [str(path)]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    try:
                        st = e.stat(follow_symlinks=False)
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                            total += st.st_blocks * 512
                        else:
                            if st.st_nlink > 1:
                                key = (st.st_dev, st.st_ino)
                                if key in seen:
                                    continue
                                seen.add(key)
                            total += st.st_blocks * 512
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def esc(s) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ").strip()


def code(text: str) -> str:
    text = (text or "").rstrip()
    return f"```\n{text if text else '(nothing / not available)'}\n```"


def table(headers, rows) -> str:
    if not rows:
        return "_(none)_"
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    for r in rows:
        out.append("| " + " | ".join(esc(c) for c in r) + " |")
    return "\n".join(out)


def get_home() -> Path:
    if os.geteuid() == 0 and os.environ.get("SUDO_USER"):
        try:
            return Path(pwd.getpwnam(os.environ["SUDO_USER"]).pw_dir)
        except KeyError:
            pass
    return Path.home()


def safe(name: str, fn, *a, **kw):
    """Run one collector; one failure must never kill the whole report."""
    log(name)
    try:
        return fn(*a, **kw)
    except Exception as e:  # noqa: BLE001
        log(f"   ! {name} failed: {type(e).__name__}: {e}")
        return {"error": f"{type(e).__name__}: {e}"}


# --------------------------------------------------------------------------- #
# Collectors
# --------------------------------------------------------------------------- #

def collect_system(home: Path) -> dict:
    d: dict = {}
    osr = {}
    try:
        for line in Path("/etc/os-release").read_text(errors="replace").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                osr[k] = v.strip().strip('"')
    except OSError:
        pass
    d["os"] = osr.get("PRETTY_NAME", platform.platform())
    d["ubuntu_base"] = osr.get("UBUNTU_CODENAME", "")
    mint = {}
    try:
        for line in Path("/etc/linuxmint/info").read_text(errors="replace").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                mint[k] = v.strip().strip('"')
    except OSError:
        pass
    d["linuxmint"] = {k: mint[k] for k in ("RELEASE", "CODENAME", "EDITION") if k in mint}
    d["hostname"] = platform.node()
    d["user"] = home.name
    d["home"] = str(home)
    d["kernel"] = platform.release()
    d["arch"] = platform.machine()
    d["desktop"] = os.environ.get("XDG_CURRENT_DESKTOP", "")
    d["session_type"] = os.environ.get("XDG_SESSION_TYPE", "")
    d["shell"] = os.environ.get("SHELL", "")

    try:
        for line in Path("/proc/cpuinfo").read_text(errors="replace").splitlines():
            if line.lower().startswith("model name"):
                d["cpu"] = line.split(":", 1)[1].strip()
                break
    except OSError:
        pass
    d["cpu_threads"] = os.cpu_count()

    try:
        mem = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            k, _, v = line.partition(":")
            mem[k] = int(v.split()[0]) * 1024 if v.split() else 0
        d["ram_total"] = mem.get("MemTotal")
        d["swap_total"] = mem.get("SwapTotal")
    except (OSError, ValueError):
        pass

    try:
        secs = float(Path("/proc/uptime").read_text().split()[0])
        d["uptime"] = str(dt.timedelta(seconds=int(secs)))
    except (OSError, ValueError):
        pass

    if have("lspci"):
        _, out, _ = run(["lspci"], 20)
        d["gpu_pci"] = [l.split(": ", 1)[-1] for l in out.splitlines()
                        if re.search(r"VGA|3D controller|Display controller", l, re.I)]
    if have("nvidia-smi"):
        rc, out, _ = run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version",
                          "--format=csv,noheader"], 20)
        d["nvidia_smi"] = out.strip() if rc == 0 else "nvidia-smi present but failed"
    if have("python3"):
        pass
    return d


def collect_disk() -> dict:
    d: dict = {}
    _, out, _ = run(["df", "-h", "-x", "tmpfs", "-x", "devtmpfs", "-x", "squashfs",
                     "-x", "overlay", "-x", "efivarfs"], 30)
    d["df"] = out
    _, out, _ = run(["lsblk", "-o", "NAME,SIZE,TYPE,FSTYPE,MOUNTPOINT"], 30)
    d["lsblk"] = out
    try:
        u = shutil.disk_usage("/")
        d["root"] = {"total": u.total, "used": u.used, "free": u.free}
    except OSError:
        pass
    return d


def collect_space(home: Path, quick: bool, big_mb: int) -> dict:
    d: dict = {"home_top": [], "big_files": [], "known_places": [], "skipped": quick}

    # Well-known space hogs (computed with our own walker; no permissions needed).
    places = [
        (home / ".cache", "General app caches (safe to clear most of it)"),
        (home / ".cache/pip", "pip download/wheel cache  (pip cache purge)"),
        (home / ".cache/huggingface", "Hugging Face model cache"),
        (home / ".cache/torch", "PyTorch hub cache"),
        (home / ".ollama", "Ollama models"),
        (home / ".local/share/Trash", "Trash (empty it to reclaim)"),
        (home / ".local/share/pipx", "pipx apps + their venvs"),
        (home / ".local/share/flatpak", "Flatpak apps (user)"),
        (home / ".npm", "npm cache"),
        (home / ".nvm", "nvm Node versions"),
        (home / ".pyenv", "pyenv Python versions"),
        (home / ".cargo", "Rust cargo (registry + binaries)"),
        (home / ".rustup", "Rust toolchains"),
        (home / ".conda", "conda envs/pkgs (user)"),
        (home / "miniconda3", "Miniconda"),
        (home / "anaconda3", "Anaconda"),
        (home / "miniforge3", "Miniforge"),
        (home / "go", "Go workspace"),
        (home / "snap", "Snap per-user data"),
        (home / ".var/app", "Flatpak app data"),
        (home / ".local/share/docker", "Rootless docker data"),
        (home / ".config/Code", "VS Code settings/cache"),
        (home / ".vscode", "VS Code extensions"),
        (Path("/var/cache/apt"), "apt downloaded .deb cache (sudo apt clean)"),
        (Path("/var/log"), "System logs"),
        (Path("/var/lib/snapd"), "Snap packages (system)"),
        (Path("/var/lib/flatpak"), "Flatpak apps (system)"),
        (Path("/var/lib/docker"), "Docker images/volumes (needs root to read)"),
        (Path("/opt"), "Manually installed software"),
        (Path("/usr/local"), "Manually installed software"),
        (Path("/swapfile"), "Swap file"),
    ]
    if not quick:
        for p, note in places:
            if p.exists() and not p.is_symlink():
                try:
                    size = p.stat().st_size if p.is_file() else dir_size(p)
                except OSError:
                    size = None
                d["known_places"].append({"path": str(p), "note": note, "bytes": size})
        d["known_places"].sort(key=lambda x: x["bytes"] or 0, reverse=True)

        # Top-level folders in the home directory (du is much faster than Python).
        rc, out, _ = run(["du", "-x", "-B1", "-d1", str(home)], 900)
        rows = []
        for line in out.splitlines():
            m = re.match(r"^(\d+)\s+(.*)$", line)
            if m and m.group(2) != str(home):
                rows.append({"path": m.group(2), "bytes": int(m.group(1))})
            elif m:
                d["home_total"] = int(m.group(1))
        rows.sort(key=lambda x: x["bytes"], reverse=True)
        d["home_top"] = rows[:40]

        # Big files in home.
        rc, out, _ = run(["find", str(home), "-xdev", "-type", "f", f"-size", f"+{big_mb}M",
                          "-printf", "%s\t%p\n"], 600)
        files = []
        for line in out.splitlines():
            s, _, p = line.partition("\t")
            if s.isdigit():
                files.append({"path": p, "bytes": int(s)})
        files.sort(key=lambda x: x["bytes"], reverse=True)
        d["big_files"] = files[:40]
        d["big_mb"] = big_mb

    if have("journalctl"):
        _, out, _ = run(["journalctl", "--disk-usage"], 20)
        d["journal"] = out.strip()
    return d


def collect_apt() -> dict:
    d: dict = {}
    if not have("dpkg-query"):
        return {"error": "dpkg-query not found (not a Debian/Ubuntu/Mint system?)"}
    rc, out, err = run(["dpkg-query", "-W", "-f=${db:Status-Abbrev}\\t${Package}\\t${Version}\\t"
                        "${Installed-Size}\\t${Architecture}\\n"], 180)
    manual = set()
    if have("apt-mark"):
        _, mout, _ = run(["apt-mark", "showmanual"], 120)
        manual = {l.strip() for l in mout.splitlines() if l.strip()}
        _, hout, _ = run(["apt-mark", "showhold"], 60)
        d["held"] = [l.strip() for l in hout.splitlines() if l.strip()]
    pkgs = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) >= 5 and parts[0].startswith("ii"):
            try:
                size_kb = int(parts[3]) if parts[3] else 0
            except ValueError:
                size_kb = 0
            pkgs.append({"name": parts[1], "version": parts[2], "size_kb": size_kb,
                         "arch": parts[4], "manual": parts[1] in manual or
                         parts[1].split(":")[0] in manual})
    pkgs.sort(key=lambda p: p["name"])
    d["packages"] = pkgs
    d["count"] = len(pkgs)
    d["manual_count"] = sum(1 for p in pkgs if p["manual"])
    d["total_size_bytes"] = sum(p["size_kb"] for p in pkgs) * 1024
    d["biggest"] = sorted(pkgs, key=lambda p: p["size_kb"], reverse=True)[:30]
    d["kernels"] = [p for p in pkgs if re.match(r"linux-(image|headers|modules)", p["name"])]

    # Sources / PPAs
    srcs = []
    files = ["/etc/apt/sources.list"] + sorted(glob.glob("/etc/apt/sources.list.d/*"))
    for f in files:
        try:
            lines = []
            for line in Path(f).read_text(errors="replace").splitlines():
                s = line.strip()
                if s and not s.startswith("#") and (s.startswith(("deb", "URIs", "Suites", "Components", "Types"))):
                    lines.append(s)
            if lines:
                srcs.append({"file": f, "lines": lines[:60]})
        except OSError:
            continue
    d["sources"] = srcs

    if have("apt"):
        _, uout, _ = run(["apt", "list", "--upgradable"], 60)
        d["upgradable"] = [l for l in uout.splitlines() if "/" in l and "upgradable" in l]
    return d


def collect_other_managers() -> dict:
    """Raw text output of every extra package manager that exists on this machine."""
    jobs = [
        ("snap", "Snap packages", ["snap", "list"]),
        ("flatpak", "Flatpak apps", ["flatpak", "list", "--columns=name,application,version,origin,installation,size"]),
        ("pipx", "pipx apps", ["pipx", "list", "--short"]),
        ("uv_tools", "uv tools", ["uv", "tool", "list"]),
        ("uv_pythons", "uv-managed Pythons", ["uv", "python", "list", "--only-installed"]),
        ("npm_global", "npm global packages", ["npm", "ls", "-g", "--depth=0"]),
        ("yarn_global", "yarn global packages", ["yarn", "global", "list"]),
        ("pnpm_global", "pnpm global packages", ["pnpm", "ls", "-g", "--depth=0"]),
        ("cargo", "Cargo-installed binaries", ["cargo", "install", "--list"]),
        ("rustup", "Rust toolchains", ["rustup", "toolchain", "list"]),
        ("gem", "Ruby gems", ["gem", "list", "--local"]),
        ("composer", "PHP composer global", ["composer", "global", "show"]),
        ("conda_envs", "conda environments", ["conda", "env", "list"]),
        ("pyenv", "pyenv Python versions", ["pyenv", "versions"]),
        ("brew", "Homebrew (Linuxbrew)", ["brew", "list", "--versions"]),
        ("dotnet", ".NET SDKs", ["dotnet", "--list-sdks"]),
        ("go_env", "Go environment", ["go", "env", "GOPATH", "GOROOT", "GOVERSION"]),
        ("docker_images", "Docker images", ["docker", "images"]),
        ("docker_containers", "Docker containers (all)", ["docker", "ps", "-a"]),
        ("docker_volumes", "Docker volumes", ["docker", "volume", "ls"]),
        ("docker_df", "Docker disk usage", ["docker", "system", "df"]),
        ("ollama", "Ollama local models", ["ollama", "list"]),
        ("vscode", "VS Code extensions", ["code", "--list-extensions", "--show-versions"]),
        ("crontab", "Your cron jobs", ["crontab", "-l"]),
    ]
    out: dict = {}
    for key, title, cmd in jobs:
        if not have(cmd[0]):
            continue
        log(f"   {title}")
        rc, so, se = run(cmd, 60)
        text = so.strip()
        if not text and rc != 0:
            text = f"(command failed: {(se or '').strip().splitlines()[0] if se.strip() else 'no output'})"
        out[key] = {"title": title, "command": " ".join(cmd), "output": text}
    return out


PY_SNIPPET = r'''
import json, sys, os, site, sysconfig
out = {"version": sys.version.split()[0], "executable": sys.executable,
       "prefix": sys.prefix, "packages": [], "externally_managed": False,
       "user_site": None}
try:
    out["externally_managed"] = os.path.exists(os.path.join(sysconfig.get_path("stdlib"), "EXTERNALLY-MANAGED"))
except Exception:
    pass
try:
    out["user_site"] = site.getusersitepackages()
except Exception:
    pass
try:
    from importlib import metadata
    seen = set()
    for d in metadata.distributions():
        try:
            name = d.metadata["Name"]
            ver = d.version
            loc = str(d._path.parent) if getattr(d, "_path", None) else ""
        except Exception:
            continue
        if not name:
            continue
        key = (name.lower(), loc)
        if key in seen:
            continue
        seen.add(key)
        out["packages"].append([name, ver, loc])
except Exception as e:
    out["error"] = repr(e)
print(json.dumps(out))
'''


def find_pythons(home: Path) -> list[str]:
    """Every real Python interpreter we can find (system first, so a venv can't shadow it)."""
    cands: list[str] = []
    for d in ("/usr/bin", "/usr/local/bin"):
        for p in sorted(glob.glob(f"{d}/python3*")):
            if re.fullmatch(r"python3(\.\d+)?", os.path.basename(p)):
                cands.append(p)
    cands += sorted(glob.glob(str(home / ".pyenv/versions/*/bin/python")))
    for base in ("miniconda3", "anaconda3", "miniforge3", "mambaforge", "micromamba"):
        cands.append(str(home / base / "bin/python"))
        cands += sorted(glob.glob(str(home / base / "envs/*/bin/python")))
    cands += ["/opt/conda/bin/python"]
    cands += sorted(glob.glob(str(home / ".local/share/uv/python/*/bin/python3")))
    for name in ("python3", "python"):
        w = shutil.which(name, path=ENV.get("PATH"))
        if w:
            cands.append(w)
    seen, result = set(), []
    for c in cands:
        if os.path.isfile(c) and os.access(c, os.X_OK):
            real = os.path.realpath(c)
            if real not in seen:
                seen.add(real)
                result.append(c)
    return result


def collect_pythons(home: Path) -> list:
    result = []
    for py in find_pythons(home):
        log(f"   {py}")
        rc, out, err = run([py, "-c", PY_SNIPPET], 60)
        info: dict = {"command": py, "real_path": os.path.realpath(py)}
        if rc == 0:
            try:
                info.update(json.loads(out.strip().splitlines()[-1]))
            except (ValueError, IndexError):
                info["error"] = "could not parse output"
        else:
            info["error"] = (err or "failed").strip().splitlines()[-1] if (err or "").strip() else "failed"
        rc, pv, pe = run([py, "-m", "pip", "--version"], 30)
        info["pip"] = pv.strip() if rc == 0 else "pip not installed for this interpreter"
        info["packages"] = sorted(info.get("packages", []), key=lambda p: p[0].lower())
        result.append(info)
    return result


def _parse_cfg(path: Path) -> dict:
    cfg = {}
    try:
        for line in path.read_text(errors="replace").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                cfg[k.strip().lower()] = v.strip()
    except OSError:
        pass
    return cfg


def _packages_from_site(site_dirs) -> list:
    pkgs, seen_dirs = [], set()
    for sd in site_dirs:
        real = os.path.realpath(sd)
        if real in seen_dirs:  # lib64 is usually a symlink to lib
            continue
        seen_dirs.add(real)
        try:
            for name in os.listdir(sd):
                if name.endswith(".dist-info"):
                    base = name[:-len(".dist-info")]
                    n, _, v = base.rpartition("-")
                    if n:
                        pkgs.append([n, v])
                elif name.endswith(".egg-info"):
                    parts = name[:-len(".egg-info")].split("-")
                    pkgs.append([parts[0], parts[1] if len(parts) > 1 else ""])
        except OSError:
            continue
    pkgs.sort(key=lambda p: p[0].lower())
    return pkgs


def _conda_packages(env: Path) -> list:
    pkgs = []
    try:
        for name in os.listdir(env / "conda-meta"):
            if name.endswith(".json"):
                parts = name[:-5].rsplit("-", 2)
                if len(parts) == 3:
                    pkgs.append([parts[0], parts[1]])
    except OSError:
        pass
    pkgs.sort(key=lambda p: p[0].lower())
    return pkgs


def scan_environments(home: Path, extra_roots, quick: bool) -> dict:
    roots = [home, Path("/opt"), Path("/srv"), Path("/usr/local/lib")] + [Path(r).expanduser() for r in extra_roots]
    roots = [r for r in roots if r.is_dir()]
    prune_paths = {str(home / p) for p in (
        ".cache/pip", ".cache/huggingface", ".cache/mozilla", ".cache/google-chrome",
        ".cache/chromium", ".local/share/Trash", ".mozilla", ".steam", ".local/share/Steam",
        ".ollama", "snap",
    )}
    prune_names = {".git", ".hg", ".svn", "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache"}

    venvs, node_mods, seen_roots = [], [], set()
    for root in roots:
        if str(root.resolve()) in seen_roots:
            continue
        seen_roots.add(str(root.resolve()))
        for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
            here = Path(dirpath)
            # --- is this directory itself an environment? ---
            kind = None
            if "pyvenv.cfg" in filenames:
                kind = "venv/virtualenv"
            elif "conda-meta" in dirnames and "bin" in dirnames:
                kind = "conda env"
            elif "bin" in dirnames and "lib" in dirnames and \
                    (here / "bin/activate").is_file() and (here / "bin/python").exists():
                kind = "legacy virtualenv"
            if kind:
                entry = {"path": str(here), "kind": kind}
                cfg = _parse_cfg(here / "pyvenv.cfg") if kind != "conda env" else {}
                entry["python_version"] = cfg.get("version") or cfg.get("version_info") or ""
                entry["base_python"] = cfg.get("home", "")
                entry["system_site_packages"] = cfg.get("include-system-site-packages", "")
                py = here / "bin/python"
                entry["broken"] = (kind != "conda env") and not py.exists()
                if kind == "conda env":
                    entry["packages"] = _conda_packages(here)
                    for pk in entry["packages"]:
                        if pk[0] == "python" and not entry["python_version"]:
                            entry["python_version"] = pk[1]
                else:
                    sites = glob.glob(str(here / "lib*/python*/site-packages"))
                    entry["packages"] = _packages_from_site(sites)
                entry["package_count"] = len(entry["packages"])
                entry["size_bytes"] = dir_size(here)
                try:
                    entry["modified"] = dt.datetime.fromtimestamp(here.stat().st_mtime).strftime("%Y-%m-%d")
                except OSError:
                    entry["modified"] = ""
                venvs.append(entry)
                dirnames[:] = []  # don't walk inside an environment
                continue
            # --- prune ---
            keep = []
            for dn in dirnames:
                full = os.path.join(dirpath, dn)
                if dn in prune_names or full in prune_paths:
                    continue
                if dn == "node_modules":
                    node_mods.append(full)
                    continue
                keep.append(dn)
            dirnames[:] = keep

    venvs.sort(key=lambda v: v["size_bytes"], reverse=True)
    nm = []
    for p in node_mods:
        nm.append({"path": p, "bytes": dir_size(p)})
    nm.sort(key=lambda x: x["bytes"], reverse=True)
    return {"venvs": venvs, "node_modules": nm, "scanned_roots": [str(r) for r in roots]}


TOOLS = [
    ("Python 3", ["python3", "--version"]), ("python (unversioned)", ["python", "--version"]),
    ("pip", ["pip", "--version"]), ("pip3", ["pip3", "--version"]), ("pipx", ["pipx", "--version"]),
    ("uv", ["uv", "--version"]), ("poetry", ["poetry", "--version"]), ("conda", ["conda", "--version"]),
    ("pyenv", ["pyenv", "--version"]),
    ("Node.js", ["node", "--version"]), ("npm", ["npm", "--version"]), ("yarn", ["yarn", "--version"]),
    ("pnpm", ["pnpm", "--version"]), ("bun", ["bun", "--version"]), ("deno", ["deno", "--version"]),
    ("Java runtime", ["java", "-version"]), ("Java compiler", ["javac", "-version"]),
    ("Kotlin", ["kotlin", "-version"]), ("Go", ["go", "version"]), ("Rust compiler", ["rustc", "--version"]),
    ("Cargo", ["cargo", "--version"]), ("GCC", ["gcc", "--version"]), ("G++", ["g++", "--version"]),
    ("Clang", ["clang", "--version"]), ("make", ["make", "--version"]), ("CMake", ["cmake", "--version"]),
    ("Ruby", ["ruby", "--version"]), ("RubyGems", ["gem", "--version"]), ("PHP", ["php", "--version"]),
    ("Composer", ["composer", "--version"]), ("Perl", ["perl", "--version"]), ("Lua", ["lua", "-v"]),
    ("R", ["R", "--version"]), ("Julia", ["julia", "--version"]), (".NET", ["dotnet", "--version"]),
    ("Swift", ["swift", "--version"]), ("Dart", ["dart", "--version"]), ("Haskell (ghc)", ["ghc", "--version"]),
    ("Elixir", ["elixir", "--version"]),
    ("git", ["git", "--version"]), ("Docker", ["docker", "--version"]), ("Podman", ["podman", "--version"]),
    ("SQLite", ["sqlite3", "--version"]), ("PostgreSQL client", ["psql", "--version"]),
    ("MySQL client", ["mysql", "--version"]), ("Redis", ["redis-server", "--version"]),
    ("nginx", ["nginx", "-v"]), ("VS Code", ["code", "--version"]), ("Vim", ["vim", "--version"]),
    ("Neovim", ["nvim", "--version"]), ("tmux", ["tmux", "-V"]), ("curl", ["curl", "--version"]),
    ("wget", ["wget", "--version"]), ("ffmpeg", ["ffmpeg", "-version"]), ("Ollama", ["ollama", "--version"]),
]


def collect_tools() -> dict:
    found, missing = [], []
    for label, cmd in TOOLS:
        path = shutil.which(cmd[0], path=ENV.get("PATH"))
        if not path:
            missing.append(label)
            continue
        rc, so, se = run(cmd, 15)
        text = (so + "\n" + se).strip()
        ver = ""
        for line in text.splitlines():
            line = line.strip()
            if line and not line.lower().startswith("warning"):
                ver = line
                break
        found.append({"name": label, "command": cmd[0], "path": path,
                      "realpath": os.path.realpath(path), "version": ver})
    return {"found": found, "missing": missing}


def collect_manual_software(home: Path) -> list:
    """What sits in the places where hand-installed stuff usually lives."""
    spots = [
        ("/opt", "Manually installed software"),
        ("/usr/local/bin", "Manually installed commands"),
        (str(home / ".local/bin"), "User commands (pipx, pip --user, scripts)"),
        (str(home / "bin"), "User commands"),
        (str(home / ".cargo/bin"), "Cargo binaries"),
        (str(home / "go/bin"), "Go binaries"),
        (str(home / "Applications"), "AppImages / apps"),
        (str(home / ".nvm/versions/node"), "nvm Node versions"),
        (str(home / ".pyenv/versions"), "pyenv Python versions"),
        (str(home / ".sdkman/candidates"), "SDKMAN tools"),
        (str(home / ".rustup/toolchains"), "Rust toolchains"),
        (str(home / ".local/share/applications"), "Custom .desktop launchers"),
    ]
    out = []
    for path, note in spots:
        p = Path(path)
        if not p.is_dir():
            continue
        entries = []
        try:
            names = sorted(os.listdir(p))
        except OSError:
            continue
        for name in names[:300]:
            fp = p / name
            try:
                if fp.is_symlink():
                    entries.append({"name": name, "size": None, "note": f"-> {os.readlink(fp)}"})
                elif fp.is_dir():
                    sz = dir_size(fp) if str(p) not in ("/usr/local/bin",) else None
                    entries.append({"name": name + "/", "size": sz, "note": ""})
                else:
                    entries.append({"name": name, "size": fp.stat().st_size,
                                    "note": "AppImage" if name.lower().endswith(".appimage") else ""})
            except OSError:
                continue
        out.append({"path": path, "note": note, "count": len(names), "entries": entries})
    return out


# --------------------------------------------------------------------------- #
# Report writer
# --------------------------------------------------------------------------- #

def build_markdown(data: dict) -> str:
    L: list[str] = []
    add = L.append
    sysd = data["system"] if isinstance(data.get("system"), dict) else {}
    add(f"# PC Inventory: {sysd.get('hostname', '?')}")
    add(f"_Generated {data['generated']} by pc_inventory.py_  ")
    add("_Contains your username, folder names and software list. Skim it before sharing it publicly._\n")

    # ---- summary ----
    add("## Summary\n")
    rows = []
    if "os" in sysd:
        mint = sysd.get("linuxmint") or {}
        extra = f" (Mint {mint.get('RELEASE', '')} {mint.get('CODENAME', '')})".replace("  ", " ") if mint else ""
        rows.append(("OS", f"{sysd['os']}{extra}"))
        rows.append(("Kernel / arch", f"{sysd.get('kernel', '')} / {sysd.get('arch', '')}"))
        rows.append(("Desktop / session", f"{sysd.get('desktop', '')} / {sysd.get('session_type', '')}"))
        rows.append(("CPU", f"{sysd.get('cpu', '?')} ({sysd.get('cpu_threads', '?')} threads)"))
        rows.append(("RAM / swap", f"{human(sysd.get('ram_total'))} / {human(sysd.get('swap_total'))}"))
        gpu = "; ".join(sysd.get("gpu_pci", [])) or "unknown"
        if sysd.get("nvidia_smi"):
            gpu += f" | NVIDIA: {sysd['nvidia_smi']}"
        rows.append(("GPU", gpu))
        rows.append(("Uptime", sysd.get("uptime", "")))
    disk = data.get("disk", {})
    if isinstance(disk, dict) and "root" in disk:
        r = disk["root"]
        rows.append(("Root disk", f"{human(r['used'])} used of {human(r['total'])}, {human(r['free'])} free"))
    apt = data.get("apt", {})
    if isinstance(apt, dict) and "count" in apt:
        rows.append(("apt packages", f"{apt['count']} installed ({apt['manual_count']} manually chosen), "
                                      f"{human(apt['total_size_bytes'])}"))
        rows.append(("apt upgradable", str(len(apt.get("upgradable", [])))))
    om = data.get("other_managers", {})
    for key, label in (("snap", "snap apps"), ("flatpak", "flatpak apps"), ("pipx", "pipx apps")):
        if key in om:
            n = len([l for l in om[key]["output"].splitlines() if l.strip()])
            rows.append((label, f"~{max(n - 1, 0) if key in ('snap', 'flatpak') else n} entries"))
    py = data.get("pythons", [])
    if isinstance(py, list):
        rows.append(("Python interpreters", ", ".join(f"{p.get('version', '?')}" for p in py) or "none found"))
    env = data.get("environments", {})
    if isinstance(env, dict) and "venvs" in env:
        tot = sum(v["size_bytes"] for v in env["venvs"])
        rows.append(("Virtual environments", f"{len(env['venvs'])} found, {human(tot)} total"))
        rows.append(("node_modules folders", f"{len(env['node_modules'])} found, "
                                              f"{human(sum(n['bytes'] for n in env['node_modules']))} total"))
    tools = data.get("tools", {})
    if isinstance(tools, dict) and "found" in tools:
        rows.append(("Languages/tools found", str(len(tools["found"]))))
    add(table(["What", "Value"], rows))

    sp = data.get("space", {})
    if isinstance(sp, dict) and sp.get("home_top"):
        add("\n**Biggest things in your home folder:**\n")
        add(table(["Size", "Path"], [(human(x["bytes"]), x["path"]) for x in sp["home_top"][:8]]))

    # ---- contents ----
    add("\n## Contents\n")
    for i, t in enumerate(["System and hardware", "Disk and space usage", "Languages and dev tools",
                           "Python interpreters and their packages", "Virtual environments",
                           "apt packages", "Other package managers", "Manually installed software"], 1):
        add(f"{i}. {t}")

    # ---- 1 system ----
    add("\n## 1. System and hardware\n")
    if "error" in sysd:
        add(f"Error: {sysd['error']}")
    else:
        add(table(["Key", "Value"], [(k, json.dumps(v) if isinstance(v, (dict, list)) else v)
                                     for k, v in sysd.items() if k not in ("gpu_pci",)]))

    # ---- 2 disk ----
    add("\n## 2. Disk and space usage\n")
    if isinstance(disk, dict) and "df" in disk:
        add("### Filesystems\n")
        add(code(disk["df"]))
        add("### Block devices\n")
        add(code(disk.get("lsblk", "")))
    if isinstance(sp, dict):
        if sp.get("skipped"):
            add("_Quick mode: folder/file size scans were skipped._\n")
        if sp.get("home_top"):
            add(f"### Home folder breakdown (total {human(sp.get('home_total'))})\n")
            add(table(["Size", "Path"], [(human(x["bytes"]), x["path"]) for x in sp["home_top"]]))
        if sp.get("known_places"):
            add("\n### Known space hogs (caches, toolchains, managers)\n")
            add(table(["Size", "Path", "What it is"],
                      [(human(x["bytes"]), x["path"], x["note"]) for x in sp["known_places"]]))
            add("\n_Docker data and some /var folders need root to read fully; their sizes may be low or 0._")
        if sp.get("big_files"):
            add(f"\n### Largest files in home (over {sp.get('big_mb')} MB)\n")
            add(table(["Size", "Path"], [(human(x["bytes"]), x["path"]) for x in sp["big_files"]]))
        if sp.get("journal"):
            add(f"\n**systemd journal:** {sp['journal']}")

    # ---- 3 tools ----
    add("\n## 3. Languages and dev tools\n")
    if isinstance(tools, dict) and "found" in tools:
        add(table(["Tool", "Version", "Location", "Real path"],
                  [(t["name"], t["version"], t["path"], t["realpath"] if t["realpath"] != t["path"] else "")
                   for t in tools["found"]]))
        add("\n**Not installed:** " + (", ".join(tools["missing"]) or "(none)"))

    # ---- 4 pythons ----
    add("\n## 4. Python interpreters and their packages\n")
    add("_This is the `pip list` for every Python on the machine, including system "
        "(`dist-packages`), user (`~/.local`), pyenv and conda ones._\n")
    if isinstance(py, list):
        for p in py:
            add(f"### {p['command']}  (Python {p.get('version', '?')})\n")
            add(f"- Real path: `{p['real_path']}`")
            add(f"- pip: {p.get('pip', '')}")
            add(f"- Externally managed (PEP 668, needs venv/pipx): {p.get('externally_managed', False)}")
            add(f"- User site: `{p.get('user_site')}`")
            if p.get("error"):
                add(f"- Error: {p['error']}")
            pk = p.get("packages", [])
            add(f"- Packages visible: **{len(pk)}**\n")
            if pk:
                by_loc: dict = {}
                for n, v, loc in pk:
                    by_loc.setdefault(loc or "(unknown location)", []).append(f"{n}=={v}")
                for loc, items in sorted(by_loc.items()):
                    add(f"**{loc}** ({len(items)})")
                    add(code("\n".join(items)))

    # ---- 5 venvs ----
    add("\n## 5. Virtual environments\n")
    if isinstance(env, dict) and "venvs" in env:
        add("Scanned: " + ", ".join(f"`{r}`" for r in env["scanned_roots"]) + "\n")
        vs = env["venvs"]
        add(table(["Size", "Path", "Kind", "Python", "Packages", "Last modified", "Broken?"],
                  [(human(v["size_bytes"]), v["path"], v["kind"], v["python_version"],
                    v["package_count"], v["modified"], "YES" if v["broken"] else "") for v in vs]))
        add("\n### Package list per environment\n")
        for v in vs:
            add(f"#### {v['path']}\n")
            add(f"{v['kind']}, Python {v['python_version'] or '?'}, {human(v['size_bytes'])}, "
                f"{v['package_count']} packages" + (f", base: `{v['base_python']}`" if v["base_python"] else "") + "\n")
            add(code("\n".join(f"{n}=={ver}" if ver else n for n, ver in v["packages"])))
        add("\n### node_modules folders (largest first)\n")
        add(table(["Size", "Path"], [(human(n["bytes"]), n["path"]) for n in env["node_modules"][:50]]))
    else:
        add(f"Error: {env}")

    # ---- 6 apt ----
    add("\n## 6. apt packages\n")
    if isinstance(apt, dict) and "packages" in apt:
        add(f"{apt['count']} packages, {human(apt['total_size_bytes'])} installed size. "
            f"**{apt['manual_count']}** were installed by you (manual); the rest are dependencies.\n")
        if apt.get("held"):
            add("**Held packages:** " + ", ".join(apt["held"]) + "\n")
        add("### Software sources / PPAs\n")
        for s in apt.get("sources", []):
            add(f"`{s['file']}`")
            add(code("\n".join(s["lines"])))
        add("### Kernels (old ones can be removed to free space)\n")
        add(table(["Package", "Version", "Size"], [(k["name"], k["version"], human(k["size_kb"] * 1024))
                                                    for k in apt["kernels"]]))
        add("\n### 30 biggest packages\n")
        add(table(["Package", "Version", "Size"], [(k["name"], k["version"], human(k["size_kb"] * 1024))
                                                    for k in apt["biggest"]]))
        if apt.get("upgradable"):
            add(f"\n### Upgradable ({len(apt['upgradable'])})\n")
            add(code("\n".join(apt["upgradable"])))
        add("\n### Manually installed packages (the ones you or Mint chose)\n")
        add(code("\n".join(f"{p['name']} {p['version']}" for p in apt["packages"] if p["manual"])))
        add("\n### ALL installed packages\n")
        add(table(["Package", "Version", "Size", "Arch", "Manual?"],
                  [(p["name"], p["version"], human(p["size_kb"] * 1024), p["arch"], "yes" if p["manual"] else "")
                   for p in apt["packages"]]))
    else:
        add(f"{apt}")

    # ---- 7 other managers ----
    add("\n## 7. Other package managers and tools\n")
    if isinstance(om, dict) and om:
        for key, item in om.items():
            add(f"### {item['title']}\n`{item['command']}`")
            add(code(item["output"]))
    else:
        add("_None of snap / flatpak / pipx / npm / cargo / docker / ... were found or they were empty._")

    # ---- 8 manual ----
    add("\n## 8. Manually installed software and user command folders\n")
    for spot in data.get("manual_software", []) if isinstance(data.get("manual_software"), list) else []:
        add(f"### {spot['path']}  _({spot['note']}, {spot['count']} entries)_\n")
        add(table(["Name", "Size", "Note"], [(e["name"], human(e["size"]) if e["size"] is not None else "", e["note"])
                                             for e in spot["entries"]]))
    add(f"\n---\n_Done in {data.get('elapsed', '?')} s._")
    return "\n".join(L) + "\n"


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #

def main() -> int:
    ap = argparse.ArgumentParser(description="Full Linux Mint inventory: packages, venvs, languages, disk usage.")
    ap.add_argument("-o", "--out", help="output folder (default: ~/pc_inventory)")
    ap.add_argument("--quick", action="store_true", help="skip the slow folder/file size scans")
    ap.add_argument("--scan", action="append", default=[], metavar="DIR",
                    help="extra folder to search for virtual environments (repeatable)")
    ap.add_argument("--big-mb", type=int, default=200, help="list files bigger than this many MB (default 200)")
    ap.add_argument("--no-json", action="store_true", help="don't write the .json file")
    args = ap.parse_args()

    if not sys.platform.startswith("linux"):
        print("This script is written for Linux.", file=sys.stderr)
        return 1
    if os.geteuid() == 0:
        log("Note: running as root. Works, but run as your normal user for the cleanest results.")

    home = get_home()
    out_dir = Path(args.out).expanduser() if args.out else home / "pc_inventory"
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        print(f"Cannot create output folder {out_dir}: {e}", file=sys.stderr)
        return 1

    data: dict = {"generated": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
    data["system"] = safe("System + hardware", collect_system, home)
    data["disk"] = safe("Filesystems", collect_disk)
    data["tools"] = safe("Languages and dev tools", collect_tools)
    data["apt"] = safe("apt packages", collect_apt)
    data["other_managers"] = safe("Other package managers", collect_other_managers)
    data["pythons"] = safe("Python interpreters + pip packages", collect_pythons, home)
    data["environments"] = safe("Virtual environments + node_modules (can take a minute)",
                                scan_environments, home, args.scan, args.quick)
    data["manual_software"] = safe("Manually installed software", collect_manual_software, home)
    data["space"] = safe("Disk usage" + (" (quick mode)" if args.quick else " (slowest step)"),
                         collect_space, home, args.quick, args.big_mb)
    data["elapsed"] = round(time.time() - START, 1)

    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    host = re.sub(r"[^A-Za-z0-9_.-]", "_", platform.node() or "pc")
    md_path = out_dir / f"pc_inventory_{host}_{stamp}.md"
    md_path.write_text(build_markdown(data), encoding="utf-8")
    log(f"Wrote {md_path}  ({human(md_path.stat().st_size)})")
    if not args.no_json:
        js_path = md_path.with_suffix(".json")
        js_path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
        log(f"Wrote {js_path}  ({human(js_path.stat().st_size)})")
    log("Done.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        sys.exit(130)
