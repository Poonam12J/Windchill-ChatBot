"""
knowledge_base.py
-----------------
Index the Windchill training-material folder (PowerPoint, Word, PDF, Excel)
and answer free-text questions with the best-matching slide/section, quoted
verbatim with its source.

* One chunk per slide (.pptx), heading section (.docx), page (.pdf) or sheet (.xlsx).
* Ranked with BM25; deck/slide titles are weighted higher than body text.
* The index is cached in data/kb_index.json and refreshed incrementally
  (only new/changed files are re-parsed).

Folder location: env var KB_DIR, default "OneDrive_1_6-16-2026 (1)" next to app.py.
"""

import hashlib
import io
import json
import math
import os
import re
import threading
from collections import Counter, defaultdict

from src.logger import get_logger

log = get_logger("knowledge_base")

BASE_DIR   = os.path.dirname(os.path.abspath(__file__))
KB_DIR     = os.path.abspath(os.path.join(BASE_DIR, os.environ.get("KB_DIR", "OneDrive_1_6-16-2026 (1)")))
DATA_DIR   = os.path.join(BASE_DIR, "data")
INDEX_PATH = os.path.join(DATA_DIR, "kb_index.json")
IMG_DIR    = os.path.join(DATA_DIR, "kb_images")

INDEX_VERSION   = 2
SUPPORTED_EXTS  = {".pptx", ".docx", ".pdf", ".xlsx"}
MIN_CHUNK_CHARS = 40          # drop title-only / "Thank you" slides
MIN_IMAGE_BYTES = 4000        # drop icons / bullets
MIN_COVERAGE    = 0.75        # share of query terms a chunk must contain to count as a match
GENERIC_SECTION = re.compile(r"summary|take[- ]?aways?|^content$|agenda|demonstration|exercise|thank you", re.IGNORECASE)

# Common Windchill abbreviations -> expansion (applied to queries and documents)
ACRONYMS = {
    "cn":    "change notice",
    "ecn":   "engineering change notice",
    "cr":    "change request",
    "ecr":   "engineering change request",
    "pr":    "problem report",
    "bom":   "bill of materials",
    "ebom":  "engineering bom",
    "mbom":  "manufacturing bom",
    "sbom":  "service bom",
    "cdi":   "controlled documented information",
    "opdm":  "one product data model",
    "qrc":   "quick reference card",
    "3pp":   "third party products",
    "cad":   "computer aided design",
    "qr":    "quick release",
    "dmr":   "device master record",
}

STOPWORDS = set("""
a an the and or of to in on for with by at from is are was were be been being do does did
how what which who whom when where why can could should would will shall may might must
i me my we our you your it its this that these those there here as into about if then than
so not no yes please tell show explain give get want need using use windchill
difference between versus vs
""".split())


# ---------------------------------------------------------------------------
# Text helpers
# ---------------------------------------------------------------------------

def _stem(tok: str) -> str:
    for suf in ("ings", "ing", "ies", "ied", "es", "ed", "s"):
        if len(tok) > len(suf) + 2 and tok.endswith(suf):
            base = tok[: -len(suf)]
            return base + "y" if suf in ("ies", "ied") else base
    # 'complete' / 'completing' / 'completed' -> 'complet'
    if len(tok) > 4 and tok.endswith("e"):
        return tok[:-1]
    return tok


def tokenize(text: str, expand: bool = True) -> list:
    toks = []
    for raw in re.findall(r"[a-z0-9]+", (text or "").lower()):
        if expand and raw in ACRONYMS:
            # Index/search the expansion only, so 'CN' and 'change notice' are equivalent.
            toks.extend(_stem(t) for t in re.findall(r"[a-z0-9]+", ACRONYMS[raw]) if t not in STOPWORDS)
            continue
        if raw in STOPWORDS or len(raw) < 2:
            continue
        toks.append(_stem(raw))
    return toks


# Query-side synonyms (stemmed): any member of a group satisfies that query term.
SYNONYMS = [
    {"creat", "initiat"},
    {"variance", "deviation"},
    {"delet", "remov"},
    {"modify", "edit", "updat"},
    {"find", "search", "locat"},
    {"issu", "problem", "error"},
]


def _query_groups(query: str) -> list:
    groups = []
    for t in dict.fromkeys(tokenize(query)):
        g = {t}
        for syn in SYNONYMS:
            if t in syn:
                g |= syn
        groups.append((t, g))
    return groups


def _clean_title(stem: str) -> str:
    """'015-030 Completing Tasks in Windchill' -> 'Completing Tasks in Windchill'."""
    t = re.sub(r"^\d{3}(-\d{3})?\s*", "", stem.strip())
    t = re.sub(r"^(QRC|MP4)\s*[-–—]?\s*", "", t, flags=re.IGNORECASE)
    t = re.sub(r"\s*\(\d+/\d+\)$", "", t)       # 'Approve a Variance (1/2)'
    return t.strip() or stem


def _chunk_id(rel: str, loc: str) -> str:
    return hashlib.sha1(f"{rel}|{loc}".encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Extractors  -> list of {loc, section, text, images}
# ---------------------------------------------------------------------------

def _iter_shapes(shapes):
    for sh in shapes:
        if sh.shape_type == 6 and hasattr(sh, "shapes"):     # GROUP
            yield from _iter_shapes(sh.shapes)
        else:
            yield sh


def _slide_pictures(slide):
    """Yield (blob, ext) for every picture on a slide, in a stable order."""
    for sh in _iter_shapes(slide.shapes):
        if sh.shape_type == 13:                               # PICTURE
            try:
                yield sh.image.blob, sh.image.ext
            except Exception:
                continue


def _table_lines(table) -> list:
    lines = []
    for row in table.rows:
        cells = [c.text.strip().replace("\n", " / ") for c in row.cells]
        cells = [c for i, c in enumerate(cells) if c and (i == 0 or c != cells[i - 1])]
        if not cells:
            continue
        if len(cells) > 1 and re.fullmatch(r"\d+[.)]?", cells[0]):
            lines.append(f"{cells[0].rstrip('.)')}. {' | '.join(cells[1:])}")
        else:
            lines.append(" | ".join(cells))
    return lines


def _extract_pptx(path: str, deck_title: str) -> list:
    from pptx import Presentation

    prs = Presentation(path)
    slides = []
    pic_counts = Counter()
    for idx, slide in enumerate(prs.slides, 1):
        title = ""
        try:
            if slide.shapes.title is not None:
                title = slide.shapes.title.text.strip()
        except Exception:
            pass
        lines = []
        for sh in _iter_shapes(slide.shapes):
            if getattr(sh, "has_table", False) and sh.has_table:
                lines.extend(_table_lines(sh.table))
            elif getattr(sh, "has_text_frame", False) and sh.has_text_frame:
                for p in sh.text_frame.paragraphs:
                    t = "".join(r.text for r in p.runs).strip() or p.text.strip()
                    if t:
                        lines.append(t)
        notes = ""
        try:
            if slide.has_notes_slide:
                notes = slide.notes_slide.notes_text_frame.text.strip()
        except Exception:
            pass
        pics = []
        for n, (blob, ext) in enumerate(_slide_pictures(slide)):
            h = hashlib.sha1(blob).hexdigest()
            pic_counts[h] += 1
            pics.append((n, h, len(blob), ext))
        slides.append((idx, title, lines, notes, pics))

    chunks = []
    seen_text = set()
    deck_key = deck_title.lower()

    def is_deck_title(line: str) -> bool:
        return _clean_title(line).lower() == deck_key

    for idx, title, lines, notes, pics in slides:
        # Drop the deck title / repeated headers from the body; use the first
        # remaining short line as the section name when there is no title.
        body = [l for l in lines if not is_deck_title(l) and l != title]
        section = title if title and not is_deck_title(title) else ""
        if not section and body and len(body[0]) <= 80 and not re.match(r"^\d+[.)]\s", body[0]):
            section = body.pop(0)
        text = "\n".join(body)
        if notes:
            text += ("\n" if text else "") + notes
        if len(text) < MIN_CHUNK_CHARS:
            continue
        key = (section, text)
        if key in seen_text:
            continue
        seen_text.add(key)
        # Skip logos/backgrounds: tiny images or images repeated on many slides.
        images = [n for n, h, size, _ext in pics
                  if size >= MIN_IMAGE_BYTES and (pic_counts[h] < 3 or len(slides) < 3)]
        chunks.append({
            "loc": f"Slide {idx}", "slide": idx, "section": section,
            "text": text, "images": images[:6],
        })
    return chunks


def _extract_docx(path: str) -> list:
    from docx import Document

    doc = Document(path)
    chunks, section, lines = [], "", []

    def flush():
        text = "\n".join(lines).strip()
        if len(text) >= MIN_CHUNK_CHARS:
            chunks.append({"loc": section or f"Part {len(chunks) + 1}", "section": section,
                           "text": text, "images": []})

    for p in doc.paragraphs:
        t = p.text.strip()
        if not t:
            continue
        style = (p.style.name if p.style is not None else "") or ""
        if style.lower().startswith(("heading", "title")) and len(t) <= 150:
            flush()
            section, lines = t, []
        else:
            lines.append(t)
            if sum(len(l) for l in lines) > 2500:       # keep chunks focused
                flush()
                lines = []
    flush()
    for ti, table in enumerate(doc.tables, 1):
        rows = []
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            cells = [c for i, c in enumerate(cells) if c and (i == 0 or c != cells[i - 1])]
            if cells:
                rows.append(" | ".join(cells))
        text = "\n".join(rows)
        if len(text) >= MIN_CHUNK_CHARS:
            chunks.append({"loc": f"Table {ti}", "section": rows[0][:80] if rows else "",
                           "text": text[:4000], "images": []})
    return chunks


def _extract_pdf(path: str) -> list:
    from PyPDF2 import PdfReader

    chunks = []
    for i, page in enumerate(PdfReader(path).pages, 1):
        try:
            text = (page.extract_text() or "").strip()
        except Exception:
            text = ""
        if len(text) >= MIN_CHUNK_CHARS:
            first = text.splitlines()[0].strip()
            chunks.append({"loc": f"Page {i}", "section": first[:80], "text": text, "images": []})
    return chunks


def _extract_xlsx(path: str) -> list:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    chunks = []
    for ws in wb.worksheets:
        rows = []
        for row in ws.iter_rows(values_only=True):
            cells = [str(c).strip() for c in row if c not in (None, "")]
            if cells:
                rows.append(" | ".join(cells))
            if len(rows) >= 400:
                break
        text = "\n".join(rows)
        if len(text) >= MIN_CHUNK_CHARS:
            chunks.append({"loc": f"Sheet {ws.title}", "section": ws.title, "text": text[:6000], "images": []})
    wb.close()
    return chunks


def _extract(path: str, deck_title: str) -> list:
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pptx":
        return _extract_pptx(path, deck_title)
    if ext == ".docx":
        return _extract_docx(path)
    if ext == ".pdf":
        return _extract_pdf(path)
    if ext == ".xlsx":
        return _extract_xlsx(path)
    return []


# ---------------------------------------------------------------------------
# Index
# ---------------------------------------------------------------------------

class KnowledgeBase:
    def __init__(self, root: str = KB_DIR, index_path: str = INDEX_PATH):
        self.root = root
        self.index_path = index_path
        self.chunks: list = []
        self.by_id: dict = {}
        self.ready = False
        self._lock = threading.Lock()
        self._postings: dict = {}
        self._doc_len: list = []
        self._heads: list = []
        self._titles: list = []
        self._avg_len = 0.0
        self._idf: dict = {}

    # -- building ------------------------------------------------------------
    def _scan(self) -> dict:
        found = {}
        if not os.path.isdir(self.root):
            log.warning("Knowledge base folder not found: %s", self.root)
            return found
        for dirpath, _dirs, files in os.walk(self.root):
            for f in files:
                if f.startswith("~$") or os.path.splitext(f)[1].lower() not in SUPPORTED_EXTS:
                    continue
                full = os.path.join(dirpath, f)
                rel = os.path.relpath(full, self.root)
                st = os.stat(full)
                found[rel] = {"mtime": int(st.st_mtime), "size": st.st_size}
        return found

    def build(self, force: bool = False) -> None:
        cache = {}
        if not force and os.path.exists(self.index_path):
            try:
                with open(self.index_path, encoding="utf-8") as fh:
                    data = json.load(fh)
                if data.get("version") == INDEX_VERSION and data.get("root") == self.root:
                    cache = data.get("files", {})
            except Exception:
                log.exception("Could not read KB cache; rebuilding")

        files = self._scan()
        out, parsed = {}, 0
        for rel, stamp in sorted(files.items()):
            old = cache.get(rel)
            if old and old.get("mtime") == stamp["mtime"] and old.get("size") == stamp["size"]:
                out[rel] = old
                continue
            stem = os.path.splitext(os.path.basename(rel))[0]
            title = _clean_title(stem)
            try:
                chunks = _extract(os.path.join(self.root, rel), title)
            except Exception as exc:
                log.warning("KB: failed to parse %s: %s", rel, exc)
                chunks = []
            for c in chunks:
                c["id"] = _chunk_id(rel, c["loc"])
            out[rel] = {**stamp, "title": title, "chunks": chunks}
            parsed += 1

        if parsed or set(out) != set(cache):
            os.makedirs(os.path.dirname(self.index_path), exist_ok=True)
            with open(self.index_path, "w", encoding="utf-8") as fh:
                json.dump({"version": INDEX_VERSION, "root": self.root, "files": out}, fh, ensure_ascii=False)

        chunks = []
        for rel, info in out.items():
            folder = os.path.dirname(rel)
            for c in info.get("chunks", []):
                chunks.append({**c, "file": rel, "title": info.get("title", ""), "folder": folder})
        self._index(chunks)
        log.info("Knowledge base ready: %d chunks from %d files (%d parsed) in %s",
                 len(chunks), len(out), parsed, self.root)

    def _index(self, chunks: list) -> None:
        postings = defaultdict(dict)
        doc_len, heads, titles = [], [], []
        for i, c in enumerate(chunks):
            folder_name = _clean_title(os.path.basename(c["folder"])) if c["folder"] else ""
            head = tokenize(f"{c['title']} {c['section']}")
            folder_toks = tokenize(folder_name)
            heads.append(set(head) | set(folder_toks))
            titles.append(set(tokenize(c["title"])))
            tf = Counter(tokenize(c["text"]))
            for t in head:
                tf[t] += 3                      # title/section boost
            for t in folder_toks:
                tf[t] += 1
            for t, n in tf.items():
                postings[t][i] = n
            doc_len.append(sum(tf.values()))
        n_docs = max(len(chunks), 1)
        idf = {t: math.log(1 + (n_docs - len(p) + 0.5) / (len(p) + 0.5)) for t, p in postings.items()}
        with self._lock:
            self.chunks = chunks
            self.by_id = {c["id"]: c for c in chunks}
            self._postings = dict(postings)
            self._doc_len = doc_len
            self._heads = heads
            self._titles = titles
            self._avg_len = (sum(doc_len) / len(doc_len)) if doc_len else 0.0
            self._idf = idf
            self.ready = True

    def build_async(self) -> None:
        def run():
            try:
                self.build()
            except Exception:
                log.exception("Knowledge base build failed")
        threading.Thread(target=run, name="kb-build", daemon=True).start()

    # -- search --------------------------------------------------------------
    def search(self, query: str, k: int = 5) -> list:
        """Return up to k hits: [{chunk, score, coverage}] best first."""
        groups = _query_groups(query)
        if not groups or not self.ready:
            return []
        q_terms = [t for t, _g in groups]
        with self._lock:
            postings, doc_len, avg, idf, chunks, heads, titles = (
                self._postings, self._doc_len, self._avg_len, self._idf, self.chunks, self._heads, self._titles)
        k1, b = 1.5, 0.75
        scores, matched = defaultdict(float), defaultdict(set)
        for t, group in groups:
            for term in group:
                weight = 1.0 if term == t else 0.7      # synonyms count slightly less
                for i, tf in postings.get(term, {}).items():
                    denom = tf + k1 * (1 - b + b * doc_len[i] / (avg or 1))
                    scores[i] += weight * idf.get(term, 0) * tf * (k1 + 1) / denom
                    matched[i].add(t)

        how_to = bool(re.match(r"\s*(how|steps?|procedure)\b", query, re.IGNORECASE))
        what_is = bool(re.match(r"\s*(what|define|definition|explain|meaning)\b", query, re.IGNORECASE))
        hits = []
        for i, s in scores.items():
            c = chunks[i]
            coverage = len(matched[i]) / len(q_terms)
            # Reward chunks whose deck/slide/folder title contains the question's terms.
            head_cov = sum(1 for _t, g in groups if g & heads[i]) / len(groups)
            s *= 1 + head_cov
            # Prefer specific titles: share of the deck title explained by the question.
            title_toks = titles[i]
            if title_toks:
                all_q = set().union(*(g for _t, g in groups))
                s *= 1 + 0.5 * len(title_toks & all_q) / len(title_toks)
            if GENERIC_SECTION.search(c["section"] or ""):
                s *= 0.6
            base = os.path.basename(c["file"]).lower()
            if how_to and base.startswith("qrc"):
                s *= 1.3
            if what_is and "introduction" in c["title"].lower():
                s *= 1.2
            hits.append((s * (0.5 + coverage), coverage, i))
        hits.sort(reverse=True)

        out, per_file, seen = [], Counter(), set()
        for s, cov, i in hits:
            c = chunks[i]
            # Same deck is stored in several folders; show each slide once.
            fingerprint = (c["section"], c["text"][:300])
            if per_file[c["file"]] >= 2 or fingerprint in seen:
                continue
            per_file[c["file"]] += 1
            seen.add(fingerprint)
            out.append({"chunk": c, "score": round(s, 2), "coverage": round(cov, 2),
                        "terms": len(q_terms)})
            if len(out) >= k:
                break
        return out

    @staticmethod
    def is_confident(hit: dict | None) -> bool:
        """A hit is a trustworthy 'match' if it covers enough of the question's terms."""
        if not hit:
            return False
        need = 0.6 if hit.get("terms", 0) >= 5 else MIN_COVERAGE
        return hit["coverage"] >= need and hit["score"] >= 5

    def context_for(self, chunk: dict, max_chars: int = 3000) -> str:
        """Best chunk text, extended with the following slides of the same deck
        when the hit is a short slide (e.g. a section intro)."""
        text = chunk["text"]
        if len(text) >= 400 or "slide" not in chunk:
            return text
        siblings = sorted((c for c in self.chunks if c["file"] == chunk["file"] and c.get("slide", 0) > chunk["slide"]),
                          key=lambda c: c["slide"])
        for c in siblings[:3]:
            addition = (f"\n{c['section']}\n" if c["section"] else "\n") + c["text"]
            if len(text) + len(addition) > max_chars:
                break
            text += addition
        return text

    # -- images / files ------------------------------------------------------
    def image_path(self, chunk_id: str, n: int) -> str | None:
        """Extract picture #n of a slide on demand and return its cached path."""
        c = self.by_id.get(chunk_id)
        if not c or "slide" not in c or n not in c.get("images", []):
            return None
        os.makedirs(IMG_DIR, exist_ok=True)
        for f in os.listdir(IMG_DIR):
            if f.startswith(f"{chunk_id}_{n}."):
                return os.path.join(IMG_DIR, f)
        from pptx import Presentation

        prs = Presentation(os.path.join(self.root, c["file"]))
        slide = prs.slides[c["slide"] - 1]
        for i, (blob, ext) in enumerate(_slide_pictures(slide)):
            if i == n:
                out = os.path.join(IMG_DIR, f"{chunk_id}_{n}.{ext}")
                with open(out, "wb") as fh:
                    fh.write(blob)
                return out
        return None

    def file_path(self, rel: str) -> str | None:
        """Resolve a KB-relative path, refusing anything outside the KB folder."""
        full = os.path.abspath(os.path.join(self.root, rel))
        if os.path.commonpath([full, self.root]) != self.root or not os.path.isfile(full):
            return None
        return full


KB = KnowledgeBase()
