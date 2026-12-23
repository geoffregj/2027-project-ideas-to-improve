#!/usr/bin/env python3
"""pdf_tools.py - everyday PDF jobs (poppler, tesseract, ghostscript).
  info  FILE
  text  FILE [FIRST LAST]        extract text (digital PDFs)
  ocr   FILE [FIRST LAST]        read scanned PDFs (slow; default pages 1-3)
  merge OUT.pdf IN1.pdf IN2.pdf ...
  split IN.pdf FIRST LAST OUT.pdf
  topng FILE OUTPREFIX [PAGE]    save pages as PNG images"""
import glob, os, shutil, subprocess, sys, tempfile


def need(tool, pkg):
    if not shutil.which(tool):
        sys.exit(f"error: '{tool}' missing. Install: sudo apt install {pkg}")


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit("error: " + (r.stderr or "command failed").strip()[:300])
    return r.stdout


def pages(args, default_last):
    first = int(args[0]) if len(args) > 0 else 1
    last = int(args[1]) if len(args) > 1 else default_last
    return first, last


def main():
    a = sys.argv[1:]
    if not a:
        sys.exit(__doc__)
    cmd, rest = a[0], [os.path.expanduser(x) for x in a[1:]]
    if cmd == "info" and rest:
        need("pdfinfo", "poppler-utils"); print(run(["pdfinfo", rest[0]]))
    elif cmd == "text" and rest:
        need("pdftotext", "poppler-utils")
        f, l = pages(rest[1:], 5)
        txt = run(["pdftotext", "-layout", "-f", str(f), "-l", str(l), rest[0], "-"])
        if len(txt.strip()) < 20:
            print("SCANNED: almost no text found. Try:  pdf_tools.py ocr FILE %d %d" % (f, min(l, f + 2)))
        else:
            print(txt if len(txt) < 6000 else txt[:6000] + "\n...[cut. Ask for fewer pages at a time]")
    elif cmd == "ocr" and rest:
        need("pdftoppm", "poppler-utils"); need("tesseract", "tesseract-ocr")
        f, l = pages(rest[1:], 3)
        l = min(l, f + 9)  # max 10 pages per run: OCR is slow and heats the laptop
        tmp = tempfile.mkdtemp(prefix="ocr_")
        try:
            run(["pdftoppm", "-r", "200", "-png", "-f", str(f), "-l", str(l), rest[0], os.path.join(tmp, "p")])
            for img in sorted(glob.glob(os.path.join(tmp, "p*.png"))):
                print("--- page", int(os.path.splitext(img)[0].split("-")[-1]), "---")
                print(run(["tesseract", img, "stdout"]).strip())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        print("[OCR can contain mistakes: double-check names and numbers]")
    elif cmd == "merge" and len(rest) >= 3:
        need("gs", "ghostscript")
        run(["gs", "-dBATCH", "-dNOPAUSE", "-q", "-sDEVICE=pdfwrite", f"-sOutputFile={rest[0]}"] + rest[1:])
        print("Created:", rest[0])
    elif cmd == "split" and len(rest) == 4:
        need("gs", "ghostscript")
        run(["gs", "-dBATCH", "-dNOPAUSE", "-q", "-sDEVICE=pdfwrite", f"-dFirstPage={rest[1]}",
             f"-dLastPage={rest[2]}", f"-sOutputFile={rest[3]}", rest[0]])
        print("Created:", rest[3])
    elif cmd == "topng" and len(rest) >= 2:
        need("pdftoppm", "poppler-utils")
        extra = ["-f", rest[2], "-l", rest[2]] if len(rest) > 2 else []
        run(["pdftoppm", "-r", "150", "-png"] + extra + [rest[0], rest[1]])
        print("Created:", ", ".join(sorted(glob.glob(rest[1] + "*.png"))))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
