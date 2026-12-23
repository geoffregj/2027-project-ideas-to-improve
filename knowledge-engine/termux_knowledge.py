#!/usr/bin/env python3
"""
Termux Offline Knowledge Engine v3

Requirements
  - Python 3.8+ (standard library only)
  - OPTIONAL for PDFs (best first):
      pkg install poppler    -> pdftotext, keeps table columns
      pip install pypdf      -> fallback PDF reader

Subjects (profiles) - one folder per subject, e.g. python / law / ict
  python termux_knowledge.py --list
  python termux_knowledge.py -p law
  python termux_knowledge.py -d /some/folder      (one-off, not saved)
  inside the program:  :add law ~/KB/law   :use ict   :profiles

Commands: :use :add :remove :profiles :reset :reload :ignore :unignore :fmt
          :open :sources :dir :help  exit
  v3.1:   :quiz :flash :weak :stars :dups :all :note   (+ python termux_knowledge.py -q "question")
"""
import argparse
import atexit
import contextlib
import difflib
import fnmatch
import hashlib
import io
import json
import math
import os
import pickle
import random
import re
import shutil
import subprocess
import sys
import textwrap
import traceback
from collections import Counter, defaultdict
from pathlib import Path

try:
    from pypdf import PdfReader
    HAS_PYPDF = True
except ImportError:
    HAS_PYPDF = False

try:
    import readline  # noqa: F401  (up-arrow history)
    HAS_READLINE = True
except ImportError:           # normal on Windows
    HAS_READLINE = False

# --- CONFIG ---
BASE_DIR = Path(__file__).resolve().parent
CONFIG_FILE = BASE_DIR / "profiles.json"
CACHE_DIR = BASE_DIR / ".kb_cache"          # caches live here, not in your folders
DEFAULT_DIR = BASE_DIR / "knowledge_base"
FORMATS_FILE = BASE_DIR / "formats.md"
CACHE_VERSION = 4                            # bump when indexing logic changes
TOP_N_RESULTS = 3
MIN_CHUNK_TOKENS = 3
MAX_PRINT_CHARS = 1500
MAX_CHUNK_CHARS = 1500
EXTENSIONS = {'.md', '.txt', '.pdf'}
FENCES = ('```', '~~~')
OWN_NOTES_BOOST = 1.2                        # .md/.txt rank above PDFs
STAR_BOOST = 0.08                            # per ⭐ in a section heading (max 3)

# Never indexed, in every subject (matched against the lowercase file path)
DEFAULT_IGNORE = ['*birth*cert*', '*result*slip*', '*passport*', '*id_card*', '*national_id*',
                  '*aliases.txt']

STOP_WORDS = {
    'a', 'an', 'the', 'is', 'are', 'was', 'were', 'and', 'or', 'in', 'on',
    'at', 'to', 'for', 'of', 'with', 'by', 'it', 'that', 'this', 'as', 'be',
    'from', 'which', 'will', 'can', 'how', 'do', 'does', 'what', 'i', 'my',
    'who', 'whom', 'whats', 'define', 'explain', 'describe', 'meaning',
}

Q_START = re.compile(
    r"^\s*(?:whats?|who|whom|how|why|when|where|which|define|explain|describe|"
    r"state|list|differentiate|distinguish)\b", re.I)
DEF_Q = re.compile(
    r"^\s*(?:what(?:'s|s)?(?:\s+(?:is|are))?|who(?:'s)?(?:\s+(?:is|are))?|"
    r"define|meaning of|explain|describe)\s+(?:(?:the|an?)\s+)?(.+?)\s*\??\s*$", re.I)
DEF_VERB = re.compile(r"\b(is|are|means|refers to|defined as|is called|known as)\b", re.I)

PDF_ENGINE = ('pdftotext' if shutil.which('pdftotext')
              else 'pypdf' if HAS_PYPDF else 'none')


class Colors:
    _on = sys.stdout.isatty()
    CYAN = '\033[96m' if _on else ''
    GREEN = '\033[92m' if _on else ''
    YELLOW = '\033[93m' if _on else ''
    RED = '\033[91m' if _on else ''
    RESET = '\033[0m' if _on else ''
    BOLD = '\033[1m' if _on else ''


def rl(s):
    """Wrap colour codes so readline measures the prompt correctly."""
    return f"\001{s}\002" if (s and HAS_READLINE) else s


# --- TEXT PROCESSING ---
def tokenize(text):
    return [t for t in re.findall(r'[a-z][a-z0-9_]+', text.lower())
            if t not in STOP_WORDS]


def stem_word(w):
    """Light stemmer: file/files and study/studies land on the same stem."""
    if w.endswith('ies') and len(w) > 4:
        w = w[:-3] + 'y'
    elif w.endswith(('sses', 'xes', 'zes', 'ches', 'shes')):
        w = w[:-2]
    elif w.endswith('s') and not w.endswith(('ss', 'us', 'is')) and len(w) > 3:
        w = w[:-1]
    for suf in ('ing', 'ed'):
        if w.endswith(suf) and len(w) > len(suf) + 2:
            w = w[:-len(suf)]
            break
    if w.endswith('e') and len(w) > 3:
        w = w[:-1]
    return w


def highlight(text, stems):
    for stem in stems:
        pat = re.compile(rf'\b({re.escape(stem)}[a-z0-9_]*)\b', re.IGNORECASE)
        text = pat.sub(f"{Colors.YELLOW}{Colors.BOLD}\\1{Colors.RESET}", text)
    return text


# --- TABLE / DISPLAY HELPERS ---
def is_table_line(line):
    s = line.strip()
    return s.startswith('|') and s.count('|') >= 2


def format_table(block, width):
    rows = []
    for line in block:
        cells = [c.strip() for c in line.strip().strip('|').split('|')]
        if any(cells) and all(re.fullmatch(r':?-+:?', c) for c in cells if c):
            continue  # |---|---| separator row
        rows.append(cells)
    if not rows:
        return block
    n = max(len(r) for r in rows)
    rows = [r + [''] * (n - len(r)) for r in rows]
    widths = [max(1, max(len(r[k]) for r in rows)) for k in range(n)]
    while sum(widths) + 3 * (n - 1) > width and max(widths) > 6:
        widths[widths.index(max(widths))] -= 1
    out = []
    for ri, row in enumerate(rows):
        cells = [textwrap.wrap(c, widths[k]) or [''] for k, c in enumerate(row)]
        for li in range(max(len(c) for c in cells)):
            out.append(' | '.join(
                (cells[k][li] if li < len(cells[k]) else '').ljust(widths[k])
                for k in range(n)).rstrip())
        if ri == 0:
            out.append('-+-'.join('-' * w for w in widths))
    return out


def render_tables(text):
    width = max(30, shutil.get_terminal_size((50, 24)).columns - 1)
    lines, out, i = text.split('\n'), [], 0
    while i < len(lines):
        if is_table_line(lines[i]):
            j = i
            while j < len(lines) and is_table_line(lines[j]):
                j += 1
            if j - i >= 2:
                out.extend(format_table(lines[i:j], width))
                i = j
                continue
        out.append(lines[i])
        i += 1
    return '\n'.join(out)


def prepare_display(text):
    text = text.replace('**', '')
    text = re.sub(r'\n\s*\n(\s*\n)+', '\n\n', text)
    return render_tables(text)


# --- SENTENCES (for the direct-answer line) ---
def candidate_sentences(text, header=""):
    plain = re.sub(r'```.*?```', ' ', text, flags=re.S)
    hdr = re.sub(r'[*_`#\s]+', ' ', header.split(' > ')[-1]).strip().lower()
    out = []
    for line in plain.split('\n'):
        line = line.strip()
        if not line or line.startswith(('|', '#')) or set(line) <= set('-=_* '):
            continue
        line = re.sub(r'^[#>\-\*\+\d\.\)\s]+', '', line)
        line = re.sub(r'[*_`]+', '', line).strip()
        for s in re.split(r'(?<=[.;!?])\s+(?=[A-Z0-9])', line):
            s = s.strip()
            if len(s.split()) >= 5 and re.sub(r'\s+', ' ', s.lower()) != hdr:
                out.append(s)
    return out


def pick_answer(top, stems, subj_stems):
    """Best sentence from the top chunks (rank order wins)."""
    if not stems:
        return None
    for score, c in top:
        best, best_sc = None, 0.0
        for s in candidate_sentences(c['text'], c['header']):
            toks = {stem_word(t) for t in tokenize(s)}
            ov = sum(1 for st in stems if st in toks)
            cov = ov / len(stems)
            if cov < 0.5:
                continue
            sc = cov + (0.5 if subj_stems and DEF_VERB.search(s) else 0.0)
            if sc > best_sc:
                best, best_sc = s, sc
        if best:
            return (best[:300] + '...') if len(best) > 300 else best, c
    return None


# --- CHUNKING ---
def _is_rule(line):
    s = line.strip()
    return not s or set(s) <= set('-=_* ')


def is_toc(text):
    """True for a table-of-contents block (mostly [title](#anchor) links)."""
    lines = [l for l in text.split('\n') if l.strip() and not l.lstrip().startswith('#')]
    if len(lines) < 3:
        return False
    links = sum(1 for l in lines if re.search(r'\[[^\]]+\]\(#[^)]*\)', l))
    return links / len(lines) >= 0.6


def split_sections(content, markdown):
    """[(header, text)] - markdown by '#' headers, other text by blank lines.
    The header is a breadcrumb ("Topic > Section") so searching a topic name also
    finds its sub-sections. Heading-only blocks and tables of contents are dropped.
    Fenced code blocks and tables are never split."""
    sections, cur, header, in_fence = [], [], "", False
    stack = []

    def flush():
        text = "\n".join(cur).strip()
        cur.clear()
        if not text:
            return
        if markdown and all(l.startswith('#') or _is_rule(l) for l in text.split('\n')):
            return          # heading with no body: its title lives on in the breadcrumb
        if is_toc(text):
            return
        sections.append((header, text))

    for line in content.splitlines():
        if line.strip().startswith(FENCES):
            in_fence = not in_fence
            cur.append(line)
            continue
        if not in_fence:
            if markdown and line.startswith('#'):
                flush()
                level = len(line) - len(line.lstrip('#'))
                title = line.lstrip('#').strip()
                while stack and stack[-1][0] >= level:
                    stack.pop()
                stack.append((level, title))
                header = ' > '.join(t for _, t in stack)
                cur.append(line)
                continue
            if not markdown and not line.strip():
                flush()
                continue
        cur.append(line)
    flush()
    return sections


def _split_long(p):
    out, cur = [], ''
    for line in p.split('\n'):
        if cur and len(cur) + len(line) > MAX_CHUNK_CHARS:
            out.append(cur)
            cur = line
        else:
            cur = cur + '\n' + line if cur else line
    if cur:
        out.append(cur)
    return out


def split_pdf_page(text):
    """Pack a page's paragraphs into chunks of up to ~MAX_CHUNK_CHARS,
    keeping the line layout (so tables stay aligned)."""
    text = textwrap.dedent(text.replace('\t', '    '))
    paras = []
    for p in re.split(r'\n\s*\n', text):
        p = p.strip('\n')
        if p.strip():
            paras.extend(_split_long(p) if len(p) > MAX_CHUNK_CHARS else [p])
    packed, cur = [], ''
    for p in paras:
        if cur and len(cur) + len(p) > MAX_CHUNK_CHARS:
            packed.append(cur)
            cur = p
        else:
            cur = cur + '\n\n' + p if cur else p
    if cur:
        packed.append(cur)
    return packed


def make_chunk(source, idx, header, text, page=None, kind='.txt'):
    tokens = [stem_word(t) for t in tokenize(text + " " + header)]
    if len(tokens) < MIN_CHUNK_TOKENS:
        return None
    sig = hashlib.md5(re.sub(r'[^a-z0-9]+', ' ', text.lower()).strip().encode()).hexdigest()
    return {
        'source': source, 'chunk_id': idx, 'page': page, 'kind': kind,
        'header': header, 'text': text, 'sig': sig,
        'tf': Counter(tokens), 'length': len(tokens),
        'htf': {stem_word(t) for t in tokenize(header)},
        'stars': header.split(' > ')[-1].count('⭐'),
    }


# --- SUBJECT (PROFILE) CONFIG ---
class KB:
    def __init__(self, name, path, ignore=None):
        self.name = name
        self.path = Path(path).expanduser().resolve()
        self.ignore = list(ignore or [])

    @property
    def cache_file(self):
        h = hashlib.md5(str(self.path).encode()).hexdigest()[:10]
        return CACHE_DIR / f"{h}.pkl"

    def is_ignored(self, rel):
        low = rel.lower()
        name = Path(low).name
        return any(fnmatch.fnmatch(low, p.lower()) or fnmatch.fnmatch(name, p.lower())
                   for p in DEFAULT_IGNORE + self.ignore)


def load_config():
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding='utf-8'))
        if not isinstance(data, dict):
            data = {}
    except Exception:
        data = {}
    data.setdefault('profiles', {})
    data.setdefault('default', None)
    return data


def save_config(cfg):
    try:
        tmp = CONFIG_FILE.with_suffix('.tmp')
        tmp.write_text(json.dumps(cfg, indent=2), encoding='utf-8')
        tmp.replace(CONFIG_FILE)
    except Exception:
        print(f"{Colors.RED}[x] Could not save {CONFIG_FILE.name}{Colors.RESET}")


def kb_from_cfg(cfg, name):
    p = cfg['profiles'].get(name)
    return KB(name, p['path'], p.get('ignore', [])) if p else None


def persist(cfg, kb):
    if kb.name in cfg['profiles']:
        cfg['profiles'][kb.name]['ignore'] = kb.ignore
        save_config(cfg)


def print_profiles(cfg, active):
    if not cfg['profiles']:
        print("  No subjects yet. Create one:  :add law ~/storage/shared/KB/law\n")
        return
    for name, p in sorted(cfg['profiles'].items()):
        mark = '*' if name == active else ' '
        print(f" {mark} {name:<10} {p['path']}")
    print()


# --- LOGGING ---
def log_error(kb, context):
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        with open(CACHE_DIR / "errors.log", "a", encoding="utf-8") as f:
            f.write(f"\n--- [{kb.name}] {context} ---\n{traceback.format_exc()}")
    except Exception:
        pass


# --- FILE INDEXING ---
def short(name, n=38):
    return name if len(name) <= n else name[:n - 1] + '~'


def pdf_pages(path):
    """Yield (page_number, text) using the best available engine."""
    if PDF_ENGINE == 'pdftotext':
        r = subprocess.run(['pdftotext', '-layout', str(path), '-'],
                           capture_output=True, text=True, encoding='utf-8',
                           errors='ignore', timeout=600)
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip() or 'pdftotext failed')
        for n, page in enumerate(r.stdout.split('\f'), 1):
            if page.strip():
                yield n, page
    else:
        reader = PdfReader(str(path))
        for n, pg in enumerate(reader.pages, 1):
            try:
                text = pg.extract_text(extraction_mode="layout")
            except TypeError:
                text = pg.extract_text()
            if text and text.strip():
                yield n, text


def index_single_file(kb, rel):
    """Returns (chunks, status): 'ok', 'bad' (don't retry until edited) or 'skip' (retry later)."""
    path = kb.path / rel
    ext = path.suffix.lower()
    chunks, idx = [], 0
    try:
        if ext == '.pdf':
            if PDF_ENGINE == 'none':
                return [], 'skip'
            tty = sys.stdout.isatty()
            if tty:
                print(f"  [~] {short(rel)} ...", end="", flush=True)
            last_page = 0
            for n, text in pdf_pages(path):
                last_page = n
                for sec in split_pdf_page(text):
                    c = make_chunk(rel, idx, "", sec, page=n, kind=ext)
                    idx += 1
                    if c:
                        chunks.append(c)
            print(('\r\033[K' if tty else '') +
                  f"  {Colors.GREEN}[+] PDF: {short(rel)} ({last_page} pages){Colors.RESET}")
        else:
            content = path.read_text(encoding='utf-8', errors='ignore')
            markdown = bool(re.search(r'(?m)^#', content))
            for header, sec in split_sections(content, markdown):
                c = make_chunk(rel, idx, header, sec, kind=ext)
                idx += 1
                if c:
                    chunks.append(c)
            print(f"  {Colors.GREEN}[+] {short(rel)}{Colors.RESET}")
        return chunks, 'ok'
    except Exception as e:
        print(f"\r  {Colors.RED}[x] {short(rel)}: {str(e)[:60]}{Colors.RESET}")
        log_error(kb, f"Failed indexing {rel}")
        return [], 'bad'


# --- CACHE ---
def list_files(kb):
    out = {}
    for root, dirs, files in os.walk(kb.path):
        dirs[:] = [d for d in dirs if not d.startswith('.')]
        for f in files:
            if f.startswith('.') or Path(f).suffix.lower() not in EXTENSIONS:
                continue
            full = Path(root) / f
            rel = full.relative_to(kb.path).as_posix()
            if kb.is_ignored(rel):
                continue
            try:
                out[rel] = full.stat().st_mtime
            except OSError:
                log_error(kb, f"stat failed {rel}")
    return out


def load_cache(kb):
    f = kb.cache_file
    if not f.exists():
        return None
    try:
        with open(f, 'rb') as fh:
            c = pickle.load(fh)
        if (isinstance(c, dict) and c.get('version') == CACHE_VERSION
                and 'chunks' in c and 'mtimes' in c):
            return c
    except Exception:
        log_error(kb, "Cache load failed")
    f.unlink(missing_ok=True)
    return None


def save_cache(kb, chunks, mtimes):
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = kb.cache_file.with_suffix('.tmp')
        with open(tmp, 'wb') as fh:
            pickle.dump({'version': CACHE_VERSION, 'chunks': chunks, 'mtimes': mtimes,
                         'pdf_engine': PDF_ENGINE, 'path': str(kb.path)}, fh)
        tmp.replace(kb.cache_file)  # atomic
    except Exception:
        log_error(kb, "Cache save failed")


def load_index(kb, force=False):
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    current = list_files(kb)
    cached = None if force else load_cache(kb)
    old_all = dict(cached['mtimes']) if cached else {}
    old = dict(old_all)
    if cached and cached.get('pdf_engine') != PDF_ENGINE:
        # PDF reader changed (e.g. you installed poppler): re-read PDFs
        old = {n: m for n, m in old.items() if not n.lower().endswith('.pdf')}
    keep = {n for n, m in old.items() if current.get(n) == m}
    changed = [n for n in current if n not in keep]
    removed = [n for n in old_all if n not in current]
    chunks = [c for c in (cached['chunks'] if cached else []) if c['source'] in keep]
    new_mtimes = {n: current[n] for n in keep}

    if cached and not changed and not removed:
        print(f"{Colors.CYAN}[*] Loaded from cache.{Colors.RESET}")
        return chunks

    print(f"{Colors.CYAN}[*] Indexing: {len(changed)} new/changed, {len(removed)} removed{Colors.RESET}")
    skipped_pdfs = 0
    try:
        for n, name in enumerate(changed, 1):
            new, status = index_single_file(kb, name)
            if status == 'skip':
                skipped_pdfs += 1
            else:
                chunks.extend(new)
                new_mtimes[name] = current[name]
            if n % 8 == 0:
                save_cache(kb, chunks, new_mtimes)
    finally:
        save_cache(kb, chunks, new_mtimes)  # also runs on Ctrl+C: progress is kept
    if skipped_pdfs:
        print(f"{Colors.YELLOW}[!] {skipped_pdfs} PDFs skipped. Install: pkg install poppler "
              f"(or pip install pypdf){Colors.RESET}")
    return chunks


# --- SEARCH ---
def load_aliases(kb):
    """aliases.txt lines:  os = operating system   (script folder and/or subject folder)"""
    out = {}
    for f in (BASE_DIR / 'aliases.txt', kb.path / 'aliases.txt'):
        try:
            lines = f.read_text(encoding='utf-8', errors='ignore').splitlines()
        except OSError:
            continue
        for line in lines:
            line = line.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            a, _, b = line.partition('=')
            a, b = a.strip().lower(), b.strip().lower()
            if a and b:
                out[a] = b
    return out


def expand_query(raw, aliases):
    """Add the long form of abbreviations (and vice versa) to the token list."""
    if not aliases:
        return raw
    joined = ' '.join(raw)
    extra = []
    for abbr, full in aliases.items():
        if abbr in raw:
            extra += tokenize(full)
        elif full in joined:
            extra.append(abbr)
    return raw + [t for t in dict.fromkeys(extra) if t not in raw]


class Engine:
    def __init__(self, chunks):
        order = sorted(range(len(chunks)), key=lambda i: (
            chunks[i]['kind'] == '.pdf', len(chunks[i]['source']),
            chunks[i]['source'], chunks[i]['chunk_id']))
        seen, self.chunks, self.dups = {}, [], 0
        self.src_total = Counter(c['source'] for c in chunks)
        self.src_dup = Counter()
        for i in order:
            c = chunks[i]
            if c['sig'] in seen:
                kept = seen[c['sig']]
                if c['source'] != kept['source'] and c['source'] not in kept['also']:
                    kept['also'].append(c['source'])
                self.dups += 1
                self.src_dup[c['source']] += 1
                continue
            c = dict(c)
            c['also'] = []
            seen[c['sig']] = c
            self.chunks.append(c)

        self.postings = defaultdict(list)
        for i, c in enumerate(self.chunks):
            for t in c['tf']:
                self.postings[t].append(i)
        n = len(self.chunks)
        self.idf = {t: math.log(1 + (n - len(p) + 0.5) / (len(p) + 0.5))
                    for t, p in self.postings.items()}
        self.avg_len = (sum(c['length'] for c in self.chunks) / n) if n else 1
        self.vocab = list(self.postings)
        self.by_len = defaultdict(list)          # typo matching only looks at similar lengths
        for w in self.vocab:
            self.by_len[len(w)].append(w)

    def search(self, query, k1=1.5, b=0.75, aliases=None):
        raw = tokenize(query)
        phrase = " ".join(raw) if len(raw) > 1 else None
        expanded = expand_query(raw, aliases)
        added = expanded[len(raw):]
        stems, fixes, fixmap = [], [], {}
        for t in expanded:
            s = stem_word(t)
            if s not in self.postings and len(s) >= 4:
                pool = [w for L in range(len(s) - 2, len(s) + 3) for w in self.by_len.get(L, ())]
                m = difflib.get_close_matches(s, pool, n=1, cutoff=0.75)
                if m:
                    fixes.append((t, m[0]))
                    fixmap[t] = m[0]
                    s = m[0]
            if s not in stems:
                stems.append(s)
        if not stems:
            return [], [], [], []

        dm = DEF_Q.match(query)
        subj = []
        if dm:
            subj = [fixmap.get(t) or stem_word(t) for t in tokenize(dm.group(1))]
            subj += [stem_word(t) for t in added]

        cands = set()
        for t in stems:
            cands.update(self.postings.get(t, ()))

        scored = []
        for i in cands:
            c = self.chunks[i]
            score = 0.0
            for t in stems:
                tf = c['tf'].get(t, 0)
                if not tf:
                    continue
                idf = self.idf[t]
                denom = tf + k1 * (1 - b + b * c['length'] / self.avg_len)
                score += idf * tf * (k1 + 1) / denom
                if t in c['htf']:
                    score += 0.5 * idf
            if phrase and phrase in re.sub(r'\s+', ' ', c['text'].lower()):
                score += 2.0
            if subj:
                if sum(1 for s in subj if s in c['htf']) / len(subj) >= 0.6:
                    score += 1.5
                sents = candidate_sentences(c['text'], c['header'])
                if sents:
                    ft = {stem_word(t) for t in tokenize(sents[0])}
                    if (sum(1 for s in subj if s in ft) / len(subj) >= 0.6
                            and DEF_VERB.search(sents[0])):
                        score += 3.0
            if c['kind'] in ('.md', '.txt'):
                score *= OWN_NOTES_BOOST
            score *= 1 + STAR_BOOST * min(c.get('stars', 0), 3)
            scored.append((score, c))
        scored.sort(key=lambda x: x[0], reverse=True)
        return scored, stems, fixes, subj


# --- FORMATS (:fmt) ---
def load_formats(kb):
    sections = []
    for f in (kb.path / 'formats.md', FORMATS_FILE):
        if not f.exists():
            continue
        title, body = None, []
        for line in f.read_text(encoding='utf-8', errors='ignore').splitlines():
            if line.startswith('## '):
                if title:
                    sections.append((title, body))
                title, body = line[3:].strip(), []
            elif title:
                body.append(line)
        if title:
            sections.append((title, body))
    return sections


def print_format(title, body):
    print(f"\n{Colors.BOLD}{Colors.CYAN}{title}{Colors.RESET}")
    for line in body:
        if not line.strip().startswith(FENCES):
            print(line)
    print()


def cmd_fmt(kb, arg):
    secs = load_formats(kb)
    if not secs:
        print(f"{Colors.YELLOW}[!] No formats.md found next to the script.{Colors.RESET}\n")
        return
    if not arg:
        for i, (t, _) in enumerate(secs, 1):
            print(f"  {i}. {t}")
        print("  Use :fmt NAME or :fmt NUMBER\n")
        return
    if arg.isdigit() and 1 <= int(arg) <= len(secs):
        print_format(*secs[int(arg) - 1])
        return
    words = arg.lower().split()
    hits = [s for s in secs if all(w in s[0].lower() for w in words)]
    if not hits:
        close = difflib.get_close_matches(arg.lower(), [s[0].lower() for s in secs], n=1, cutoff=0.4)
        hits = [s for s in secs if close and s[0].lower() == close[0]]
    if not hits:
        print(f"{Colors.RED}[x] No format matches '{arg}'. Try :fmt{Colors.RESET}\n")
        return
    print_format(*hits[0])


# --- UI ---
def show(rank, score, chunk, stems, full=False):
    page = f" p.{chunk['page']}" if chunk['page'] else ""
    head = f" | {chunk['header']}" if chunk['header'] else ""
    print(f"{Colors.CYAN}--- #{rank} ({score:.1f}) {chunk['source']}{page}{head} ---{Colors.RESET}")
    text = prepare_display(chunk['text'])
    if not full and len(text) > MAX_PRINT_CHARS:
        cut = text.rfind('\n', 0, MAX_PRINT_CHARS)
        text = text[:cut if cut > 0 else MAX_PRINT_CHARS]
        text += f"\n{Colors.YELLOW}...[truncated, use :open {rank}]{Colors.RESET}"
    print(highlight(text, stems))
    if chunk['also']:
        more = f" +{len(chunk['also']) - 3}" if len(chunk['also']) > 3 else ""
        print(f"{Colors.YELLOW}(same text also in: {', '.join(chunk['also'][:3])}{more}){Colors.RESET}")
    print(f"{Colors.CYAN}{'-' * 40}{Colors.RESET}\n")


HELP = """  SEARCH
  <question>        just type it  (e.g. what is an operating system)
  :open N           full text of result N  ("open N" works too)
  :all QUERY        search every subject at once
  STUDY
  :quiz             random section -> you recall -> reveal -> y/n (misses come back more)
  :flash            same, using "Term | Explanation" table rows as flashcards
  :weak             your most-missed cards
  :stars [N]        list every section marked with N or more stars (default 3)
  :note TEXT        save your own note into my_revision.md (searchable straight away)
  SUBJECTS / INDEX
  :use NAME         switch subject
  :add NAME PATH    create a subject from a folder
  :remove NAME      forget a subject (files untouched)
  :profiles         list subjects
  :reset [all]      delete the index and rebuild
  :reload           re-scan for new/changed files
  :ignore [PAT]     show/add skip pattern (e.g. *quiz*)
  :unignore PAT     remove a skip pattern
  :dups             files whose content is duplicated elsewhere
  :fmt [NAME]       exam formats (income statement...)
  :sources          files in this subject
  :dir              current folder
  exit              quit
  Abbreviations: put lines like  os = operating system  in aliases.txt
"""

BARE_CMDS = {'help', 'reload', 'sources', 'profiles', 'dir', 'stars', 'dups',
             'quiz', 'flash', 'weak'}


# --- STUDY TOOLS ---
def progress_file(kb):
    return CACHE_DIR / f"progress_{kb.name}.json"


def load_progress(kb):
    try:
        return json.loads(progress_file(kb).read_text(encoding='utf-8'))
    except Exception:
        return {}


def save_progress(kb, data):
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = progress_file(kb).with_suffix('.tmp')
        tmp.write_text(json.dumps(data), encoding='utf-8')
        tmp.replace(progress_file(kb))
    except Exception:
        log_error(kb, "Progress save failed")


def build_quiz_cards(engine):
    cards = []
    for c in engine.chunks:
        if not c['header'] or len(c['text']) < 80:
            continue
        cards.append({'key': c['sig'], 'stars': c.get('stars', 0),
                      'front': f"{c['header']}   [{c['source']}]",
                      'back': prepare_display(c['text'])})
    return cards


def build_flash_cards(engine):
    cards = []
    for c in engine.chunks:
        topic = c['header'].split(' > ')[-1]
        prev_table = False
        for line in c['text'].split('\n'):
            if not is_table_line(line):
                prev_table = False
                continue
            cells = [x.replace('**', '').strip() for x in line.strip().strip('|').split('|')]
            if all(re.fullmatch(r':?-+:?', x) for x in cells if x):
                continue                              # |---|---| separator
            first_row, prev_table = not prev_table, True
            if first_row:
                continue                              # column titles
            if len(cells) >= 2 and cells[0] and any(cells[1:]):
                cards.append({
                    'key': hashlib.md5((c['sig'] + cells[0]).encode()).hexdigest(),
                    'stars': c.get('stars', 0),
                    'front': f"{cells[0]}   ({topic})",
                    'back': ' | '.join(x for x in cells[1:] if x)})
    return cards


def drill(kb, cards):
    if not cards:
        print(f"{Colors.YELLOW}[!] Nothing to drill here (need headed sections / tables).{Colors.RESET}\n")
        return
    prog = load_progress(kb)
    print(f"{Colors.CYAN}[*] {len(cards)} cards. Enter = reveal, q = stop. "
          f"Cards you miss come back more often.{Colors.RESET}\n")
    seen = right = 0
    prev = None
    while True:
        weights = []
        for c in cards:
            r = prog.get(c['key'], {})
            w = max(0.3, 1 + 3 * r.get('miss', 0) - r.get('hit', 0)) * (1 + 0.25 * c['stars'])
            weights.append(0.01 if (c is prev and len(cards) > 1) else w)
        card = random.choices(cards, weights)[0]
        prev = card
        print(f"{Colors.BOLD}{Colors.CYAN}? {card['front']}{Colors.RESET}")
        try:
            if input("  (Enter to reveal, q to stop) ").strip().lower() == 'q':
                break
            print()
            print(card['back'])
            print()
            g = input("  Did you know it? [y/n/q] ").strip().lower()
        except (KeyboardInterrupt, EOFError):
            print()
            break
        if g == 'q':
            break
        rec = prog.setdefault(card['key'], {'hit': 0, 'miss': 0})
        if g.startswith('y'):
            rec['hit'] += 1
            right += 1
        else:
            rec['miss'] += 1
        seen += 1
        save_progress(kb, prog)
        print(f"{Colors.CYAN}{'-' * 40}{Colors.RESET}\n")
    print(f"{Colors.GREEN}[*] Session: {right}/{seen} known.{Colors.RESET}\n")


def show_weak(kb, engine):
    prog = load_progress(kb)
    cards = {c['key']: c for c in build_quiz_cards(engine) + build_flash_cards(engine)}
    rows = sorted(((r['miss'] - r['hit'], k) for k, r in prog.items()
                   if k in cards and r['miss'] > r['hit']), reverse=True)[:10]
    if not rows:
        print("  Nothing weak yet. Use :quiz / :flash first.\n")
        return
    for score, k in rows:
        print(f"  {score:+d}  {cards[k]['front']}")
    print()


def cmd_stars(engine, arg):
    n = int(arg) if arg.isdigit() else 3
    rows = sorted({(c['source'], c['header']) for c in engine.chunks if c.get('stars', 0) >= n})
    for src, h in rows:
        print(f"  {h}   [{src}]")
    print(f"  {len(rows)} section(s) with {n}+ stars\n")


def cmd_dups(engine):
    rows = sorted(((engine.src_dup[s], t, s) for s, t in engine.src_total.items()
                   if engine.src_dup[s]), reverse=True)
    if not rows:
        print("  No duplicates.\n")
        return
    for d, t, s in rows:
        flag = '   <- fully duplicated elsewhere' if d == t else ''
        print(f"  {s}: {d}/{t} blocks duplicated{flag}")
    print()


def setup_history():
    if not HAS_READLINE:
        return
    hf = str(CACHE_DIR / 'history')
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        readline.read_history_file(hf)
    except Exception:
        pass
    readline.set_history_length(500)

    def _save():
        try:
            readline.write_history_file(hf)
        except Exception:
            pass
    atexit.register(_save)


# --- MAIN ---
def safe_activate(kb, force=False):
    if not kb.path.is_dir():
        print(f"{Colors.RED}[x] Folder not found: {kb.path}{Colors.RESET}\n")
        return None
    try:
        return Engine(load_index(kb, force))
    except KeyboardInterrupt:
        print(f"\n{Colors.YELLOW}[!] Interrupted. Progress saved; run again to continue.{Colors.RESET}\n")
        return None


def choose_kb(args, cfg):
    chosen = args.dir or os.environ.get('KNOWLEDGE_DIR')
    if chosen:
        if not Path(chosen).expanduser().is_dir():
            print(f"{Colors.RED}[x] Not a folder: {chosen}{Colors.RESET}")
            return None
        return KB('temp', chosen)
    if args.profile:
        kb = kb_from_cfg(cfg, args.profile)
        if not kb:
            print(f"{Colors.RED}[x] No subject '{args.profile}'.{Colors.RESET}")
            print_profiles(cfg, None)
        return kb
    if cfg['default'] and kb_from_cfg(cfg, cfg['default']):
        return kb_from_cfg(cfg, cfg['default'])
    DEFAULT_DIR.mkdir(parents=True, exist_ok=True)
    return KB('default', DEFAULT_DIR)


def answer_query(engine, query, aliases):
    """Run one search and print it. Returns (top results, stems)."""
    results, stems, fixes, subj = engine.search(query, aliases=aliases)
    for wrong, right in fixes:
        print(f"{Colors.YELLOW}[~] '{wrong}' -> '{right}'{Colors.RESET}")
    if not results:
        print(f"\n{Colors.RED}[x] No matching reference material.{Colors.RESET}\n")
        return [], []
    last = results[:TOP_N_RESULTS]
    print(f"\n{Colors.GREEN}{len(results)} matches, top {len(last)}:{Colors.RESET}")
    if Q_START.match(query) or query.endswith('?'):
        ans = pick_answer(last, stems, subj)
        if ans:
            sent, c = ans
            where = c['source'] + (f" p.{c['page']}" if c['page'] else "")
            print(f"\n{Colors.BOLD}{Colors.GREEN}> {highlight(sent, stems)}{Colors.RESET}")
            print(f"  ({where}{' | ' + c['header'] if c['header'] else ''})")
    print()
    for i, (score, chunk) in enumerate(last, 1):
        show(i, score, chunk, stems)
    return last, stems


def main():
    if os.name == 'nt':
        os.system('')  # switches on colour codes in the Windows console
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')  # no crashes on odd symbols
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="Offline knowledge search engine")
    ap.add_argument('-p', '--profile', help="subject name (see --list)")
    ap.add_argument('-d', '--dir', help="one-off folder (not saved). Also: $KNOWLEDGE_DIR")
    ap.add_argument('-q', '--query', help="answer one question and exit (for shell aliases)")
    ap.add_argument('--list', action='store_true', help="list subjects and exit")
    args = ap.parse_args()

    cfg = load_config()
    if args.list:
        print_profiles(cfg, cfg['default'])
        return
    kb = choose_kb(args, cfg)
    if kb is None:
        return

    if not args.query:
        os.system('clear' if os.name == 'posix' else 'cls')
        print(f"{Colors.BOLD}{Colors.CYAN}{'=' * 44}\n  OFFLINE KNOWLEDGE ENGINE v3\n{'=' * 44}{Colors.RESET}")
        print(f"{Colors.CYAN}[*] Subject: {kb.name}  |  {kb.path}\n[*] PDF reader: {PDF_ENGINE}{Colors.RESET}")
    engine = safe_activate(kb)
    if engine is None:
        return
    if args.query:
        answer_query(engine, args.query, load_aliases(kb))
        return
    if not engine.chunks:
        print(f"{Colors.YELLOW}[!] Nothing indexed in this folder. Add .md/.txt/.pdf files, "
              f"then :reload{Colors.RESET}")
    print(f"{Colors.CYAN}[*] {len(engine.chunks)} blocks ({engine.dups} duplicates hidden). "
          f":help for commands.{Colors.RESET}\n")

    setup_history()
    last, last_stems = [], []
    while True:
        prompt = (rl(Colors.BOLD + Colors.CYAN) + f"Ask [{kb.name}] > " + rl(Colors.RESET))
        try:
            query = input(prompt).strip()
        except (KeyboardInterrupt, EOFError):
            print(f"\n{Colors.GREEN}Goodbye!{Colors.RESET}")
            break
        if not query:
            continue
        low = query.lower()
        if low in ('exit', 'quit', ':q'):
            print(f"{Colors.GREEN}Goodbye!{Colors.RESET}")
            break

        # forgiving: "open 1", "reload", "quiz" work without the colon
        if not query.startswith(':'):
            parts = low.split()
            if len(parts) == 1 and parts[0] in BARE_CMDS:
                query = ':' + parts[0]
            elif len(parts) == 2 and parts[0] == 'open' and parts[1].isdigit():
                query = ':' + low

        if query.startswith(':'):
            cmd, _, arg = query.partition(' ')
            cmd, arg = cmd.lower(), arg.strip()

            if cmd == ':help':
                print(HELP)
            elif cmd == ':profiles':
                print_profiles(cfg, kb.name)
            elif cmd == ':dir':
                print(f"  {kb.name}: {kb.path}\n")
            elif cmd == ':use':
                new = kb_from_cfg(cfg, arg)
                if not new:
                    print(f"{Colors.RED}[x] No subject '{arg}'.{Colors.RESET}")
                    print_profiles(cfg, kb.name)
                    continue
                eng = safe_activate(new)
                if eng:
                    kb, engine, last = new, eng, []
                    cfg['default'] = kb.name
                    save_config(cfg)
                    print(f"{Colors.GREEN}[*] {kb.name}: {len(engine.chunks)} blocks.{Colors.RESET}\n")
            elif cmd == ':add':
                parts = arg.split(None, 1)
                if len(parts) != 2 or not re.fullmatch(r'[\w-]+', parts[0]):
                    print("  Usage: :add NAME PATH   (name: letters/digits/-/_)\n")
                    continue
                name, path = parts[0], parts[1].strip('\'"')
                if not Path(path).expanduser().is_dir():
                    print(f"{Colors.RED}[x] Not a folder: {path}{Colors.RESET}\n")
                    continue
                keep_ignore = cfg['profiles'].get(name, {}).get('ignore', [])
                cfg['profiles'][name] = {'path': str(Path(path).expanduser()), 'ignore': keep_ignore}
                new = kb_from_cfg(cfg, name)
                eng = safe_activate(new)
                if eng:
                    kb, engine, last = new, eng, []
                    cfg['default'] = name
                save_config(cfg)
                if eng:
                    print(f"{Colors.GREEN}[*] Added and switched to {name}: "
                          f"{len(engine.chunks)} blocks.{Colors.RESET}\n")
            elif cmd == ':remove':
                if arg not in cfg['profiles']:
                    print(f"{Colors.RED}[x] No subject '{arg}'.{Colors.RESET}\n")
                elif arg == kb.name:
                    print(f"{Colors.YELLOW}[!] That's the active subject. :use another first.{Colors.RESET}\n")
                else:
                    old = kb_from_cfg(cfg, arg)
                    old.cache_file.unlink(missing_ok=True)
                    del cfg['profiles'][arg]
                    if cfg['default'] == arg:
                        cfg['default'] = kb.name
                    save_config(cfg)
                    print(f"{Colors.GREEN}[*] Removed '{arg}' (your files were not touched).{Colors.RESET}\n")
            elif cmd == ':reset':
                if arg.lower() == 'all':
                    for f in CACHE_DIR.glob('*.pkl'):
                        f.unlink(missing_ok=True)
                    print(f"{Colors.YELLOW}[*] All indexes deleted. Rebuilding {kb.name}...{Colors.RESET}")
                else:
                    kb.cache_file.unlink(missing_ok=True)
                    print(f"{Colors.YELLOW}[*] Index for {kb.name} deleted. Rebuilding...{Colors.RESET}")
                eng = safe_activate(kb, force=True)
                if eng:
                    engine, last = eng, []
                    print(f"{Colors.GREEN}[*] {len(engine.chunks)} blocks.{Colors.RESET}\n")
            elif cmd == ':reload':
                eng = safe_activate(kb)        # keeps your last results, so :open still works
                if eng:
                    engine = eng
                    print(f"{Colors.GREEN}[*] {len(engine.chunks)} blocks "
                          f"({engine.dups} duplicates hidden).{Colors.RESET}\n")
            elif cmd in (':ignore', ':unignore'):
                if not arg:
                    print("  Built-in: " + ', '.join(DEFAULT_IGNORE))
                    print("  Yours:    " + (', '.join(kb.ignore) or '(none)') + "\n")
                    continue
                pat = arg.lower()
                if cmd == ':ignore' and pat not in kb.ignore:
                    kb.ignore.append(pat)
                elif cmd == ':unignore':
                    if pat not in kb.ignore:
                        print(f"{Colors.RED}[x] '{pat}' is not in your list.{Colors.RESET}\n")
                        continue
                    kb.ignore.remove(pat)
                persist(cfg, kb)
                eng = safe_activate(kb)
                if eng:
                    engine, last = eng, []
                    print(f"{Colors.GREEN}[*] Updated. {len(engine.chunks)} blocks.{Colors.RESET}\n")
            elif cmd == ':fmt':
                cmd_fmt(kb, arg)
            elif cmd == ':sources':
                counts = Counter(c['source'] for c in engine.chunks)
                for name, n in sorted(counts.items()):
                    print(f"  {name}: {n}")
                print(f"  ({engine.dups} duplicate blocks hidden)\n")
            elif cmd == ':dups':
                cmd_dups(engine)
            elif cmd == ':stars':
                cmd_stars(engine, arg)
            elif cmd == ':quiz':
                drill(kb, build_quiz_cards(engine))
            elif cmd == ':flash':
                drill(kb, build_flash_cards(engine))
            elif cmd == ':weak':
                show_weak(kb, engine)
            elif cmd == ':note':
                if not arg:
                    print("  Usage: :note your own note or mnemonic\n")
                    continue
                f = kb.path / 'my_revision.md'
                try:
                    is_new = not f.exists()
                    with open(f, 'a', encoding='utf-8') as fh:
                        if is_new:
                            fh.write("# MY REVISION NOTES\n\n")
                        fh.write(f"## Note: {arg[:50]}\n\n{arg}\n\n---\n\n")
                except OSError as e:
                    print(f"{Colors.RED}[x] Could not write {f.name}: {e}{Colors.RESET}\n")
                    continue
                eng = safe_activate(kb)
                if eng:
                    engine = eng
                    print(f"{Colors.GREEN}[*] Saved to {f.name} and indexed.{Colors.RESET}\n")
            elif cmd == ':all':
                if not arg:
                    print("  Usage: :all QUERY   (searches every subject)\n")
                    continue
                engines = [(kb.name, kb, engine)]
                for name in cfg['profiles']:
                    if name == kb.name:
                        continue
                    other = kb_from_cfg(cfg, name)
                    with contextlib.redirect_stdout(io.StringIO()):
                        eng = safe_activate(other)
                    if eng:
                        engines.append((name, other, eng))
                merged, all_stems = [], []
                for name, k, eng in engines:
                    res, st, _, _ = eng.search(arg, aliases=load_aliases(k))
                    merged.extend((s, c, name) for s, c in res[:TOP_N_RESULTS])
                    all_stems += [t for t in st if t not in all_stems]
                if not merged:
                    print(f"\n{Colors.RED}[x] No matching reference material.{Colors.RESET}\n")
                    continue
                merged.sort(key=lambda x: x[0], reverse=True)
                top = merged[:5]
                last, last_stems = [(s, c) for s, c, _ in top], all_stems
                print(f"\n{Colors.GREEN}{len(engines)} subject(s) searched, top {len(top)}:{Colors.RESET}\n")
                for i, (s, c, name) in enumerate(top, 1):
                    print(f"{Colors.YELLOW}[{name}]{Colors.RESET}")
                    show(i, s, c, all_stems)
            elif cmd == ':open':
                if arg.isdigit() and 1 <= int(arg) <= len(last):
                    n = int(arg)
                    show(n, last[n - 1][0], last[n - 1][1], last_stems, full=True)
                else:
                    print(f"{Colors.RED}[x] Usage: :open N (after a search){Colors.RESET}\n")
            else:
                print(f"{Colors.RED}[x] Unknown command. :help{Colors.RESET}\n")
            continue

        res, st = answer_query(engine, query, load_aliases(kb))
        if res:
            last, last_stems = res, st


if __name__ == "__main__":
    main()
