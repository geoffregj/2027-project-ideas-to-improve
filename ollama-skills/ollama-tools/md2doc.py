#!/usr/bin/env python3
"""md2doc.py - turn a Markdown file into docx, pdf, odt or html (uses LibreOffice).
Usage: md2doc.py INPUT.md OUTPUT.docx|pdf|odt|html
Supported: # headings, paragraphs, - bullets, 1. numbers (no nesting),
**bold**, *italic*, `code`, [links](url), | tables |, ``` code ```, ---"""
import html, os, re, shutil, sys, tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lo_convert import convert

CSS = ("body{font-family:Calibri,Arial,sans-serif;font-size:11pt}"
       "h1{font-size:20pt}h2{font-size:15pt}h3{font-size:12pt}"
       "code,pre{font-family:Courier New,monospace;font-size:10pt}"
       "td,th{padding:4px}")


def inline(t):
    t = html.escape(t, quote=False)
    t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
    t = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"(?<![*\w])\*([^*\n]+)\*(?![*\w])", r"<i>\1</i>", t)
    t = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', t)
    return t


def md_to_html(md):
    out, para, lst, code, table = [], [], None, None, []

    def end_para():
        if para:
            out.append("<p>" + inline(" ".join(para)) + "</p>")
            para.clear()

    def end_list():
        nonlocal lst
        if lst:
            out.append(f"</{lst}>")
            lst = None

    def end_table():
        if table:
            rows = [[c.strip() for c in r.strip().strip("|").split("|")] for r in table]
            rows = [r for r in rows if not all(re.fullmatch(r":?-{2,}:?", c) for c in r)]
            h = '<table border="1" cellspacing="0" cellpadding="4">'
            for i, r in enumerate(rows):
                tag = "th" if i == 0 else "td"
                h += "<tr>" + "".join(f"<{tag}>{inline(c)}</{tag}>" for c in r) + "</tr>"
            out.append(h + "</table>")
            table.clear()

    for line in md.splitlines():
        if code is not None:
            if line.strip().startswith("```"):
                out.append("<pre>" + html.escape("\n".join(code)) + "</pre>")
                code = None
            else:
                code.append(line)
            continue
        s = line.strip()
        if s.startswith("```"):
            end_para(); end_list(); end_table(); code = []
        elif s.startswith("|"):
            end_para(); end_list(); table.append(s)
        elif not s:
            end_para(); end_list(); end_table()
        elif re.match(r"^#{1,6}\s", s):
            end_para(); end_list(); end_table()
            n = len(s) - len(s.lstrip("#"))
            out.append(f"<h{n}>{inline(s[n:].strip())}</h{n}>")
        elif re.match(r"^(-{3,}|\*{3,})$", s):
            end_para(); end_list(); end_table(); out.append("<hr>")
        elif re.match(r"^[-*+]\s+", s) or re.match(r"^\d+[.)]\s+", s):
            end_para(); end_table()
            kind = "ul" if re.match(r"^[-*+]\s", s) else "ol"
            if lst != kind:
                end_list(); out.append(f"<{kind}>"); lst = kind
            out.append("<li>" + inline(re.sub(r"^([-*+]|\d+[.)])\s+", "", s)) + "</li>")
        else:
            end_list(); end_table(); para.append(s)
    end_para(); end_list(); end_table()
    return f"<html><head><meta charset='utf-8'><style>{CSS}</style></head><body>" + "\n".join(out) + "</body></html>"


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    src, dst = (os.path.abspath(os.path.expanduser(x)) for x in sys.argv[1:])
    ext = os.path.splitext(dst)[1].lower().lstrip(".")
    if ext not in ("docx", "pdf", "odt", "html"):
        sys.exit("error: output must end in .docx .pdf .odt or .html")
    if not os.path.isfile(src):
        sys.exit(f"error: input not found: {src}")
    page = md_to_html(open(src, encoding="utf-8", errors="replace").read())
    if ext == "html":
        open(dst, "w", encoding="utf-8").write(page)
        print("Created:", dst)
        return
    tmp = tempfile.mkdtemp(prefix="md2doc_")
    try:
        stem = os.path.splitext(os.path.basename(dst))[0]
        hp = os.path.join(tmp, stem + ".html")
        open(hp, "w", encoding="utf-8").write(page)
        fmt = "pdf:writer_pdf_Export" if ext == "pdf" else ext
        out = convert(hp, fmt.split(":")[0] if ext != "pdf" else "pdf", os.path.dirname(dst),
                      infilter="HTML (StarWriter)")
        print("Created:", out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
