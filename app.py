"""
app.py
------
Flask application entry point for the Windchill Assistant chatbot.

Run directly (development):
    python app.py

Run with Gunicorn (production / intranet):
    gunicorn --bind 0.0.0.0:5000 --workers 2 app:app
"""

import io
import json
import os
import time

import truststore

truststore.inject_into_ssl()

from flask import Flask, g, got_request_exception, jsonify, render_template, request, send_file, send_from_directory

from document_parser import parse_document
from knowledge_base import KB
from matcher import find_best_match
from ollama_client import ask_ollama, check_ollama_status
from src.logger import get_logger, new_request_id, LOG_FILE
from src.wc_config import API_BASE_URL, API_KEY, USERNAME, PASSWORD, TIMEOUT, MISSING_CREDS
from src.windchill_api import (
    search_parts, search_supplier_parts, get_part_documents, get_part_bom,
    get_where_used, get_part_versions, get_part_aml, search_documents,
    check_windchill_connection,
)
from src.doc_fetch import fetch_windchill_document, fetch_document_info, fetch_document_oid

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
CLOGS_DATA: list = []


def _load_clogs_data() -> list:
    """Load CLOGS codes from the pre-built JSON cache."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "clogs_codes.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return []


CLOGS_DATA = _load_clogs_data()
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")


def _get_docx_files() -> list:
    """Return all .docx files in the app directory (skip Word temp files)."""
    return sorted([
        f for f in os.listdir(BASE_DIR)
        if f.lower().endswith(".docx") and not f.startswith("~$")
    ])


def _cache_is_stale(json_path: str) -> bool:
    """Return True if any .docx is newer than the cached JSON."""
    if not os.path.exists(json_path):
        return True
    cache_mtime = os.path.getmtime(json_path)
    for fname in _get_docx_files():
        if os.path.getmtime(os.path.join(BASE_DIR, fname)) > cache_mtime:
            return True
    return False

app = Flask(__name__)
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0  # disable browser caching for static files

log = get_logger("app")
log.info("Windchill chatbot starting (pid=%s) - detailed log: %s", os.getpid(), LOG_FILE)


@app.before_request
def _log_request_start():
    g.req_id = new_request_id()
    g.req_start = time.perf_counter()
    if request.path.startswith("/api/"):
        log.info("[req %s] %s %s from %s args=%s", g.req_id, request.method, request.path,
                 request.remote_addr, dict(request.args))


@app.after_request
def _log_request_end(response):
    if request.path.startswith("/api/"):
        elapsed = (time.perf_counter() - g.get("req_start", time.perf_counter())) * 1000
        level = log.warning if response.status_code >= 400 else log.info
        level("[req %s] %s %s -> %s in %.0f ms", g.get("req_id", "-"), request.method, request.path,
              response.status_code, elapsed)
        if response.is_json and response.status_code < 500:
            payload = response.get_json(silent=True)
            if isinstance(payload, dict) and (payload.get("error") or payload.get("connected") is False):
                log.warning("[req %s] error returned to UI: %s", g.get("req_id", "-"),
                            payload.get("error") or payload.get("reason"))
    return response


def _log_unhandled_exception(sender, exception, **extra):
    log.exception("[req %s] Unhandled exception on %s %s", g.get("req_id", "-"), request.method, request.path,
                  exc_info=exception)


got_request_exception.connect(_log_unhandled_exception, app)


@app.context_processor
def _inject_asset_version():
    """Provide `asset_v(path)` for cache-busting static assets by file mtime."""
    def asset_v(rel_path: str) -> str:
        full = os.path.join(BASE_DIR, "static", rel_path.lstrip("/"))
        try:
            return str(int(os.path.getmtime(full)))
        except OSError:
            return "0"
    return {"asset_v": asset_v}

# In-memory store — populated at startup
QA_DATA: list  = []
QA_CONTEXT: str = ""


# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------

def _build_ollama_context(qa_list: list) -> str:
    """Compact plain-text context block fed to Ollama as RAG source."""
    return "\n\n".join(
        f"Q: {qa['question']}\nA: {qa['answer']}" for qa in qa_list
    )


def load_qa_data() -> None:
    """
    Load Q&A pairs from all .docx files in the app directory.
    Uses a merged JSON cache; re-parses automatically when any .docx is newer.
    """
    global QA_DATA, QA_CONTEXT

    json_path = os.path.join(DATA_DIR, "qa_data.json")

    if not _cache_is_stale(json_path):
        with open(json_path, "r", encoding="utf-8") as fh:
            QA_DATA = json.load(fh)
        log.info("Loaded %d Q&A pairs from cache", len(QA_DATA))
    else:
        docx_files = _get_docx_files()
        if not docx_files:
            log.warning("No .docx files found in the app directory.")
            QA_DATA = []
        else:
            all_pairs: list = []
            for fname in docx_files:
                fpath = os.path.join(BASE_DIR, fname)
                log.info("Parsing: %s", fname)
                try:
                    pairs, _ = parse_document(fpath, DATA_DIR, save_json=False)
                    doc_label = os.path.splitext(fname)[0]
                    for pair in pairs:
                        pair["source_doc"] = doc_label
                    all_pairs.extend(pairs)
                except PermissionError:
                    log.warning("Permission denied: '%s' — close it in Word first", fname)
                except Exception:
                    log.exception("Failed to parse '%s'", fname)

            # Reassign sequential IDs across all documents
            for i, pair in enumerate(all_pairs, 1):
                pair["id"] = i

            QA_DATA = all_pairs
            os.makedirs(DATA_DIR, exist_ok=True)
            with open(json_path, "w", encoding="utf-8") as fh:
                json.dump(QA_DATA, fh, indent=2, ensure_ascii=False)
            log.info("%d Q&A pairs from %d document(s)", len(QA_DATA), len(docx_files))

    QA_CONTEXT = _build_ollama_context(QA_DATA)


# Load data when the module is imported (works for both `python app.py`
# and Gunicorn workers)
load_qa_data()
KB.build_async()


def _kb_source(chunk: dict) -> dict:
    from urllib.parse import quote
    return {
        "title":   chunk["title"],
        "section": chunk.get("section", ""),
        "loc":     chunk["loc"],
        "file":    chunk["file"],
        "url":     "/kb/file/" + quote(chunk["file"].replace("\\", "/")),
    }


def _kb_answer(question: str):
    """Best verbatim match from the Windchill training material, or None."""
    hits = KB.search(question, k=6)
    if not hits or not KB.is_confident(hits[0]):
        return None, hits
    best = hits[0]["chunk"]
    related, seen_files = [], {best["file"]}
    for h in hits[1:]:
        c = h["chunk"]
        if c["file"] in seen_files or not KB.is_confident(h):
            continue
        seen_files.add(c["file"])
        related.append(_kb_source(c))
    heading = best["title"] + (f" — {best['section']}" if best.get("section") else "")
    return {
        "source":           "knowledge_base",
        "matched_question": heading,
        "answer":           KB.context_for(best),
        "images":           [f"/kb/image/{best['id']}/{n}" for n in best.get("images", [])],
        "confidence":       round(hits[0]["coverage"] * 100),
        "kb_source":        _kb_source(best),
        "related":          related[:4],
    }, hits


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/questions")
def get_questions():
    """Return the full question list for the left-panel sidebar."""
    return jsonify([
        {"id": qa["id"], "question": qa["question"], "source_doc": qa.get("source_doc", "")}
        for qa in QA_DATA
    ])


@app.route("/api/ask", methods=["POST"])
def ask():
    """
    Handle a question.  Resolution order:
      1. Direct lookup by ID  (user clicked a question in the panel)
      2. Fuzzy text match     (score >= threshold) against the SOP Q&A
      3. Windchill training material (knowledge base) — best verbatim match
      4. Ollama LLM fallback  (answer generated from SOP + top training excerpts)
    """
    body         = request.get_json(silent=True) or {}
    question_id  = body.get("id")
    question_text = (body.get("question") or "").strip()

    # 1 — Direct lookup
    if question_id:
        qa = next((q for q in QA_DATA if q["id"] == question_id), None)
        if qa:
            return jsonify({
                "source":           "document",
                "matched_question": qa["question"],
                "answer":           qa["answer"],
                "images":           qa["images"],
            })

    if not question_text:
        return jsonify({"error": "No question provided."}), 400

    # 2 — Fuzzy match
    matched_qa, score = find_best_match(question_text, QA_DATA)
    if matched_qa:
        return jsonify({
            "source":           "document",
            "matched_question": matched_qa["question"],
            "answer":           matched_qa["answer"],
            "images":           matched_qa["images"],
            "confidence":       round(score, 1),
        })

    # 3 — Windchill training material
    kb_result, kb_hits = _kb_answer(question_text)
    if kb_result:
        return jsonify(kb_result)

    # 4 — Ollama fallback, grounded in the SOP Q&A and the closest training excerpts
    kb_context = "\n\n".join(
        f"[{h['chunk']['title']} — {h['chunk']['loc']}]\n{h['chunk']['text'][:1200]}"
        for h in kb_hits[:3] if h["coverage"] >= 0.5
    )
    answer = ask_ollama(question_text, "\n\n".join(p for p in (kb_context, QA_CONTEXT) if p))
    return jsonify({
        "source":           "ollama",
        "matched_question": None,
        "answer":           answer,
        "images":           [],
        "related":          [_kb_source(h["chunk"]) for h in kb_hits[:3] if h["coverage"] >= 0.5],
    })


@app.route("/kb/image/<chunk_id>/<int:n>")
def kb_image(chunk_id, n):
    """Serve a screenshot from a training-material slide (extracted on demand)."""
    path = KB.image_path(chunk_id, n)
    if not path:
        return jsonify({"error": "Image not found."}), 404
    return send_file(path, max_age=86400)


@app.route("/kb/file/<path:rel>")
def kb_file(rel):
    """Download a training-material source file (restricted to the KB folder)."""
    path = KB.file_path(rel.replace("/", os.sep))
    if not path:
        return jsonify({"error": "File not found."}), 404
    return send_file(path, as_attachment=True, download_name=os.path.basename(path))


@app.route("/api/kb/status")
def kb_status():
    return jsonify({
        "ready":  KB.ready,
        "chunks": len(KB.chunks),
        "files":  len({c["file"] for c in KB.chunks}),
        "folder": KB.root,
    })


@app.route("/api/status")
def status():
    """Health check — returns QA count + Ollama availability."""
    return jsonify({
        "status":   "ok",
        "qa_count": len(QA_DATA),
        "ollama":   check_ollama_status(),
    })


@app.route("/api/reload", methods=["POST"])
def reload():
    """Force re-parse of the .docx and reload data (admin endpoint)."""
    cached = os.path.join(DATA_DIR, "qa_data.json")
    if os.path.exists(cached):
        os.remove(cached)
    load_qa_data()
    KB.build_async()
    return jsonify({"status": "reloaded", "count": len(QA_DATA)})


@app.route("/images/<path:filename>")
def serve_image(filename):
    """Serve extracted screenshots from the data/images directory."""
    images_dir = os.path.join(DATA_DIR, "images")
    return send_from_directory(images_dir, filename)


# ---------------------------------------------------------------------------
# Windchill Live API routes
# ---------------------------------------------------------------------------

@app.route("/api/windchill/status")
def windchill_status():
    """Check Windchill connectivity and credential availability."""
    if MISSING_CREDS:
        return jsonify({"connected": False, "reason": "No credentials configured in .env"})
    result = check_windchill_connection(API_BASE_URL, API_KEY, USERNAME, PASSWORD, timeout=10)
    return jsonify(result)


@app.route("/api/parts/search")
def parts_search():
    """Search Windchill parts by number, optionally filtered by view."""
    q    = (request.args.get("q")    or "").strip()
    view = (request.args.get("view") or "").strip()
    if not q:
        return jsonify({"error": "Provide a part number via ?q="}), 400
    if MISSING_CREDS:
        return jsonify({"error": "Windchill credentials not configured."}), 503

    # Supplier view → ManufacturerParts entity (different OData entity set)
    if view.lower() == "supplier":
        return jsonify(search_supplier_parts(q, API_BASE_URL, API_KEY, USERNAME, PASSWORD, TIMEOUT))

    return jsonify(search_parts(q, API_BASE_URL, API_KEY, USERNAME, PASSWORD, TIMEOUT, view=view))


@app.route("/api/parts/<path:part_id>/documents")
def part_documents(part_id):
    """Get documents linked to a part."""
    if MISSING_CREDS:
        return jsonify({"error": "Windchill credentials not configured."}), 503
    return jsonify(get_part_documents(part_id, API_BASE_URL, API_KEY, USERNAME, PASSWORD, TIMEOUT))


@app.route("/api/parts/<path:part_id>/bom")
def part_bom(part_id):
    """Get BOM (child parts) for a part."""
    if MISSING_CREDS:
        return jsonify({"error": "Windchill credentials not configured."}), 503
    return jsonify(get_part_bom(part_id, API_BASE_URL, API_KEY, USERNAME, PASSWORD, TIMEOUT))


@app.route("/api/parts/<path:part_id>/where-used")
def part_where_used(part_id):
    """Get parent assemblies that use this part."""
    if MISSING_CREDS:
        return jsonify({"error": "Windchill credentials not configured."}), 503
    return jsonify(get_where_used(part_id, API_BASE_URL, API_KEY, USERNAME, PASSWORD, TIMEOUT))


@app.route("/api/parts/<path:part_id>/versions")
def part_versions(part_id):
    """Get all versions of a part."""
    if MISSING_CREDS:
        return jsonify({"error": "Windchill credentials not configured."}), 503
    return jsonify(get_part_versions(part_id, API_BASE_URL, API_KEY, USERNAME, PASSWORD, TIMEOUT))


@app.route("/api/parts/<path:part_id>/aml")
def part_aml(part_id):
    """Get AML (Approved Manufacturer List) for a design part."""
    if MISSING_CREDS:
        return jsonify({"error": "Windchill credentials not configured."}), 503
    return jsonify(get_part_aml(part_id, API_BASE_URL, API_KEY, USERNAME, PASSWORD, TIMEOUT))


@app.route("/api/documents/search")
def documents_search():
    """Return a document card for the given number.

    Windchill on this instance requires Azure AD SSO for all document metadata
    endpoints.  We return a synthetic card so the UI can show a Download button
    without hitting an auth-blocked endpoint.
    """
    q = (request.args.get("q") or "").strip()
    if not q:
        return jsonify({"error": "Provide a document number via ?q="}), 400
    if MISSING_CREDS:
        return jsonify({"error": "Windchill credentials not configured."}), 503

    # Try metadata search first (unsupported by the proxy today, kept for forward-compat)
    result = search_documents(q, API_BASE_URL, API_KEY, USERNAME, PASSWORD, TIMEOUT)
    if not result.get("error") and result.get("value"):
        return jsonify(result)

    # Fallback: download document, parse filename + .docx core properties
    result = fetch_document_info(q, API_KEY, USERNAME, PASSWORD, API_BASE_URL)
    return jsonify(result)


@app.route("/api/documents/batch", methods=["POST"])
def documents_batch():
    """Check status of multiple documents in parallel (max 20)."""
    if MISSING_CREDS:
        return jsonify({"error": "Windchill credentials not configured."}), 503

    body    = request.get_json(silent=True) or {}
    numbers = [n.strip() for n in (body.get("numbers") or []) if n.strip()]
    if not numbers:
        return jsonify({"error": "Provide a list of document numbers."}), 400
    if len(numbers) > 20:
        return jsonify({"error": "Maximum 20 documents per batch request."}), 400

    from concurrent.futures import ThreadPoolExecutor, as_completed

    def fetch_one(num):
        r = fetch_document_info(num, API_KEY, USERNAME, PASSWORD, API_BASE_URL)
        if r.get("value"):
            return r["value"][0]
        return {"Number": num, "_error": r.get("error", "Unknown error")}

    order   = {n: i for i, n in enumerate(numbers)}
    results = [None] * len(numbers)

    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = {executor.submit(fetch_one, num): num for num in numbers}
        for future in as_completed(futures):
            num = futures[future]
            try:
                results[order[num]] = future.result()
            except Exception as exc:
                log.exception("Batch fetch failed for document %s", num)
                results[order[num]] = {"Number": num, "_error": str(exc)}

    return jsonify({"value": [r for r in results if r is not None]})


@app.route("/api/documents/fetch", methods=["POST"])
def document_fetch():
    """Download a document from Windchill by document number."""
    if MISSING_CREDS:
        return jsonify({"error": "Windchill credentials not configured."}), 503
    body       = request.get_json(silent=True) or {}
    doc_number = (body.get("number") or body.get("id") or "").strip()
    if not doc_number:
        return jsonify({"error": "Provide a document number or id in the request body."}), 400

    success, message, filename, content = fetch_windchill_document(doc_number, API_KEY, USERNAME, PASSWORD, API_BASE_URL)
    if not success:
        return jsonify({"error": message}), 502

    return send_file(
        io.BytesIO(content),
        download_name=filename,
        as_attachment=True,
    )


# ---------------------------------------------------------------------------
# Document text extraction helper
# ---------------------------------------------------------------------------

def _extract_text(content: bytes, filename: str) -> str:
    """Return plain text from document bytes (.docx or .pdf)."""
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""

    if ext == "docx":
        try:
            from docx import Document as DocxDoc
            doc = DocxDoc(io.BytesIO(content))
            return "\n".join(p.text for p in doc.paragraphs if p.text.strip())
        except Exception:
            pass

    if ext == "pdf":
        try:
            import PyPDF2
            reader = PyPDF2.PdfReader(io.BytesIO(content))
            return "\n".join(page.extract_text() or "" for page in reader.pages)
        except ImportError:
            pass  # PyPDF2 not installed
        except Exception:
            pass

    # Fallback: try UTF-8 plain text
    try:
        return content.decode("utf-8", errors="ignore")
    except Exception:
        return ""


def _build_fallback_summary(text: str, filename: str) -> str:
    """Build a lightweight extractive summary when AI summarization is unavailable."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]

    # Prefer meaningful lines and skip obvious boilerplate.
    filtered = []
    for line in lines:
        lower = line.lower()
        if lower in {"table of contents", "contents"}:
            continue
        if lower.startswith(("revision history", "document history", "approval history")):
            continue
        filtered.append(line)

    # Use the first few readable lines as a concise summary.
    bullets = []
    for line in filtered:
        if len(bullets) >= 5:
            break
        cleaned = line[:240]
        if len(cleaned.split()) < 3:
            continue
        bullets.append(cleaned)

    if not bullets:
        bullets = [text[:240].strip()] if text.strip() else []

    if not bullets:
        return (
            f"Could not generate a text summary for '{filename}'. "
            "The document content could not be extracted in a readable format."
        )

    bullet_text = "\n".join(f"- {item}" for item in bullets)
    return (
        f"AI summary is unavailable right now, so here is a quick extractive summary of '{filename}':\n\n"
        f"{bullet_text}"
    )


@app.route("/api/documents/summarize", methods=["POST"])
def document_summarize():
    """Download a Windchill document and return an AI-generated summary."""
    if MISSING_CREDS:
        return jsonify({"error": "Windchill credentials not configured."}), 503

    body       = request.get_json(silent=True) or {}
    doc_number = (body.get("number") or "").strip()
    if not doc_number:
        return jsonify({"error": "Provide a document number in the request body."}), 400

    # 1 — Download
    success, message, filename, content = fetch_windchill_document(doc_number, API_KEY, USERNAME, PASSWORD, API_BASE_URL)
    if not success:
        return jsonify({"error": message}), 502

    # 2 — Extract text
    text = _extract_text(content, filename)
    if not text.strip():
        return jsonify({
            "error": (
                f"Could not extract text from '{filename}'. "
                "Only .docx and .pdf files are supported for summarization."
            )
        }), 422

    # 3 — Truncate to ~16 000 chars to stay within LLM context
    MAX_CHARS = 16000
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + "\n\n[... document truncated ...]"

    # 4 — Summarise with Ollama
    summary = ask_ollama(
        "Please provide a comprehensive summary of this document. "
        "Include: the main purpose, key points, important procedures or steps, "
        "and any critical information an engineer should know.",
        text,
        timeout=12,
    )

    if not summary.strip() or summary.startswith("⚠️"):
        summary = _build_fallback_summary(text, filename)

    return jsonify({"summary": summary, "filename": filename})


# ---------------------------------------------------------------------------
# CLOGS code search
# ---------------------------------------------------------------------------

@app.route("/api/clogs/search")
def clogs_search():
    """Search CLOGS codes by description, code, or leaf node (case-insensitive)."""
    q = (request.args.get("q") or "").strip().lower()
    if not q:
        return jsonify({"error": "Provide a search term via ?q="}), 400

    results = [
        entry for entry in CLOGS_DATA
        if q in entry.get("description", "").lower()
        or q in entry.get("code", "").lower()
        or q in entry.get("leaf_node", "").lower()
    ]

    # Limit to 100 results to keep response size reasonable
    return jsonify({"value": results[:100], "total": len(results)})


# ---------------------------------------------------------------------------
# Windchill direct-link resolver
# ---------------------------------------------------------------------------

@app.route("/api/documents/windchill-url")
def document_windchill_url():
    """
    Return the best available Windchill URL for a document number.

    Resolution order
    ----------------
    1. OID registry (manually stored or previously auto-resolved)
    2. Auto-fetch via DocumentDownloadService metadata (no SSO required)
    3. Windchill search URL (always works as last resort)
    """
    number = (request.args.get("q") or "").strip().upper()
    if not number:
        return jsonify({"error": "Provide document number via ?q="}), 400

    from urllib.parse import quote

    # 1 — OID registry
    reg = _load_oid_registry()
    if number in reg:
        return jsonify({"url": reg[number]["direct_url"], "type": "direct"})

    # 2 — Auto-confirm via DocumentDownloadService (returns search URL on success)
    if not MISSING_CREDS:
        confirmed_url = fetch_document_oid(number, USERNAME, PASSWORD)
        if confirmed_url:
            # confirmed_url is a search URL — it is NOT a direct infoPage link
            # (WTDocument OIDs require SSO; we only get content OIDs via Basic Auth).
            # Do NOT cache or mark as "direct" — the search URL is always the same.
            return jsonify({"url": confirmed_url, "type": "search"})

    # 3 — Windchill search URL (fallback — always navigates to Windchill)
    search_url = (
        "https://www.windchill.plm.philips.com/Windchill/app/"
        f"#ptc1/tcomp/search?wd={quote(number)}"
    )
    return jsonify({"url": search_url, "type": "search"})


# ---------------------------------------------------------------------------
# Windchill OID registry  (data/doc_oids.json)
# ---------------------------------------------------------------------------
OID_REGISTRY_PATH = os.path.join(DATA_DIR, "doc_oids.json")


def _load_oid_registry() -> dict:
    if os.path.exists(OID_REGISTRY_PATH):
        try:
            with open(OID_REGISTRY_PATH, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def _save_oid_registry(reg: dict) -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(OID_REGISTRY_PATH, "w", encoding="utf-8") as f:
        json.dump(reg, f, indent=2)


@app.route("/api/documents/oids")
def document_oids():
    """Return stored Windchill OIDs for all registered document numbers."""
    return jsonify(_load_oid_registry())


@app.route("/api/documents/register-url", methods=["POST"])
def document_register_url():
    """Parse a Windchill infoPage URL and save its OID for the given doc number."""
    body   = request.get_json(silent=True) or {}
    number = (body.get("number") or "").strip().upper()
    url    = (body.get("url")    or "").strip()

    if not number or not url:
        return jsonify({"error": "Provide 'number' and 'url'."}), 400

    # The OID sits in the URL fragment after '#', e.g.:
    # #ptc1/tcomp/infoPage?ContainerOid=OR%3A...%3A286800122&oid=VR%3A...%3A11398040265&u8=1
    from urllib.parse import urlparse, parse_qs, unquote

    # Split on '#' to isolate the fragment
    fragment = url.split("#", 1)[-1] if "#" in url else url
    # Fragment query string starts after '?'
    qs_part  = fragment.split("?", 1)[-1] if "?" in fragment else fragment
    params   = parse_qs(qs_part)

    oid           = unquote(params.get("oid",          [""])[0])
    container_oid = unquote(params.get("ContainerOid", [""])[0])

    if not oid:
        return jsonify({"error": "Could not find 'oid' parameter in the URL. Make sure you copied the full Windchill URL."}), 422

    # Build canonical direct URL
    from urllib.parse import urlencode, quote
    direct_url = (
        "https://www.windchill.plm.philips.com/Windchill/app/#ptc1/tcomp/infoPage?"
        + ("ContainerOid=" + quote(container_oid, safe="") + "&" if container_oid else "")
        + "oid=" + quote(oid, safe="")
        + "&u8=1"
    )

    reg = _load_oid_registry()
    reg[number] = {"oid": oid, "container_oid": container_oid, "direct_url": direct_url}
    _save_oid_registry(reg)

    return jsonify({"number": number, "oid": oid, "direct_url": direct_url})


# ---------------------------------------------------------------------------
# Dev entry point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
