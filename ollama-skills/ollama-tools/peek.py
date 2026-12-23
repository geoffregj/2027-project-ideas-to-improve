#!/usr/bin/env python3
"""peek.py - safely look inside a file or folder without flooding memory.
Usage: peek.py PATH [--lines 30] [--path a.b.c] [--chars 2500]"""
import argparse, csv, json, os, re, subprocess, sys, zipfile


def cut(s, n):
    return s if len(s) <= n else s[:n] + f"\n...[cut: {len(s)-n} more characters]"


def human(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {u}"
        n /= 1024
    return f"{n:.1f} TB"


def do_json(p, a):
    data = json.load(open(p, encoding="utf-8", errors="replace"))
    for part in [x for x in a.jpath.split(".") if x]:
        try:
            data = data[int(part)] if isinstance(data, list) else data[part]
        except (KeyError, IndexError, ValueError):
            sys.exit(f"error: '{part}' not found here. Run again without --path to see keys.")
    here = a.jpath or "(top level)"
    if isinstance(data, dict):
        print(f"JSON object at {here} with {len(data)} keys (key: type, size in characters):")
        for k, v in data.items():
            print(f"  {k}: {type(v).__name__}, {len(json.dumps(v))}")
        print("Drill in with:  --path KEY   (use dots: --path system.cpu, numbers for list items)")
    elif isinstance(data, list):
        print(f"JSON list at {here} with {len(data)} items. First item:")
        print(cut(json.dumps(data[0], indent=1) if data else "(empty)", a.chars))
        print("Open an item with --path N  (N = 0 .. %d)" % max(len(data) - 1, 0))
    else:
        print(cut(str(data), a.chars))
    if isinstance(data, (dict, list)) and len(json.dumps(data)) <= a.chars:
        print("\nFull content:\n" + json.dumps(data, indent=1))


def do_csv(p, a):
    delim = "\t" if p.endswith(".tsv") else ","
    rows = list(csv.reader(open(p, encoding="utf-8", errors="replace"), delimiter=delim))
    print(f"{len(rows)} rows (including header). Header: {rows[0] if rows else '-'}")
    for r in rows[1:a.lines + 1]:
        print(r)


def do_pdf(p, a):
    r = subprocess.run(["pdftotext", "-l", "2", "-layout", p, "-"], capture_output=True, text=True)
    txt = r.stdout.strip()
    if len(txt) < 20:
        print("Almost no text: probably a SCANNED PDF. Use: pdf_tools.py ocr FILE 1 3")
    else:
        print(cut(txt, a.chars) + "\n[first 2 pages only; use pdf_tools.py text FILE FIRST LAST for more]")


def do_docx(p, a):
    xml = zipfile.ZipFile(p).read("word/document.xml").decode("utf-8", "replace")
    xml = re.sub(r"</w:p>", "\n", xml)
    txt = re.sub(r"<[^>]+>", "", xml)
    print(cut(txt.strip(), a.chars))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--lines", type=int, default=30)
    ap.add_argument("--json-path", "--path", dest="jpath", default="")
    ap.add_argument("--chars", type=int, default=2500)
    ap.add_argument("--newest", nargs="?", const="", default=None, metavar="EXT",
                    help="for a folder: open the most recently changed file (optionally only json, md, csv...)")
    a = ap.parse_args()
    p = os.path.expanduser(a.path)
    if not os.path.exists(p):
        sys.exit(f"error: no such file or folder: {p}")
    if os.path.isdir(p):
        from datetime import datetime
        names = [n for n in os.listdir(p) if not n.startswith(".")]
        names.sort(key=lambda n: os.path.getmtime(os.path.join(p, n)), reverse=True)
        if a.newest is not None:
            want = "." + a.newest.lstrip(".").lower() if a.newest else ""
            files = [n for n in names if os.path.isfile(os.path.join(p, n)) and n.lower().endswith(want)]
            if not files:
                sys.exit(f"error: no {want or 'matching'} files in {p}")
            p = os.path.join(p, files[0])
            print(f"NEWEST {want or 'file'} in folder (by modified time): {files[0]}")
        else:
            print(f"FOLDER {p} ({len(names)} items, NEWEST FIRST)")
            for n in names[:60]:
                fp = os.path.join(p, n)
                when = datetime.fromtimestamp(os.path.getmtime(fp)).strftime("%Y-%m-%d %H:%M")
                print(f"  {when}  " + ("[dir]     " if os.path.isdir(fp) else f"{human(os.path.getsize(fp)):>8}  ") + n)
            if len(names) > 60:
                print(f"  ...and {len(names)-60} more")
            print("Open the newest json with:  peek.py FOLDER --newest json")
            return
    ext = os.path.splitext(p)[1].lower()
    print(f"FILE {p} | {human(os.path.getsize(p))} | type {ext or 'none'}")
    try:
        if ext == ".json":
            do_json(p, a)
        elif ext in (".csv", ".tsv"):
            do_csv(p, a)
        elif ext == ".pdf":
            do_pdf(p, a)
        elif ext == ".docx":
            do_docx(p, a)
        elif ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"):
            print("IMAGE. For exact text use:  tesseract FILE stdout")
        elif ext in (".xlsx", ".pptx", ".odt", ".ods", ".doc", ".xls", ".ppt"):
            print("Office file. Convert first:  lo_convert.py FILE csv|pdf   then peek the result.")
        elif ext in (".wav", ".mp3", ".mp4", ".mkv", ".zip", ".gz", ".tar"):
            print("Binary/media file; not readable as text.")
        else:
            raw = open(p, "rb").read(200000)
            if b"\0" in raw:
                print("Binary file; not readable as text.")
                return
            lines = raw.decode("utf-8", "replace").splitlines()
            total = sum(1 for _ in open(p, "rb"))
            print(f"{total} lines. First {min(a.lines, len(lines))}:")
            print(cut("\n".join(lines[:a.lines]), a.chars * 2))
            if total > a.lines:
                print(f"[...{total - a.lines} more lines. Use --lines N for more]")
    except Exception as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
