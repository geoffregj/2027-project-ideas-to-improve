#!/usr/bin/env python3
"""lo_convert.py - convert office files with LibreOffice (headless).
Usage: lo_convert.py INPUT FORMAT [OUTDIR]
FORMAT examples: pdf, docx, xlsx, pptx, csv, odt, txt
Examples: docx->pdf, csv->xlsx, xlsx->csv, pptx->pdf"""
import os, shutil, subprocess, sys

FILTERS = {
    "docx": "docx:MS Word 2007 XML",
    "xlsx": "xlsx:Calc MS Excel 2007 XML",
    "pptx": "pptx:Impress MS PowerPoint 2007 XML",
}


def convert(src, fmt, outdir=None, infilter=None):
    src = os.path.abspath(os.path.expanduser(src))
    outdir = os.path.abspath(os.path.expanduser(outdir or os.path.dirname(src)))
    os.makedirs(outdir, exist_ok=True)
    exe = shutil.which("soffice") or shutil.which("libreoffice")
    if not exe:
        sys.exit("error: LibreOffice not found. Install: sudo apt install libreoffice")
    cmd = [exe, "-env:UserInstallation=file:///tmp/lo_profile_ollama",
           "--headless", "--norestore"]
    if infilter:
        cmd.append(f"--infilter={infilter}")
    cmd += ["--convert-to", FILTERS.get(fmt, fmt), "--outdir", outdir, src]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
    out = os.path.join(outdir, os.path.splitext(os.path.basename(src))[0] + "." + fmt)
    if r.returncode != 0 or not os.path.exists(out):
        sys.exit("error: conversion failed. " + (r.stderr or r.stdout).strip()[:300])
    return out


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    print("Created:", convert(sys.argv[1], sys.argv[2].lstrip("."),
                              sys.argv[3] if len(sys.argv) > 3 else None))
