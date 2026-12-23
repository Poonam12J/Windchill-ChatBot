"""
doc_fetch.py
------------
Download a document from Windchill by document number, via the
"dmrscreening" Windchill proxy service (see WINDCHILL_API_ENDPOINTS.md).
"""
import base64
import io
import re
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import requests

from src.logger import get_logger, new_request_id, safe_headers, log_response

log = get_logger("doc_fetch")

# Used only to build a human-facing Navigator search link in fetch_document_oid.
WINDCHILL_SERVER = "https://www.windchill.plm.philips.com"


def _headers(api_key: str, username: str, password: str = "") -> dict:
    token = base64.b64encode(f"{username}:{password}".encode()).decode()
    return {
        "X-API-Key":     api_key,
        "Authorization": f"Basic {token}",
        "Accept":        "*/*",
    }


def _filename_from_cd(cd: str, default: str) -> str:
    return cd.split("filename=")[-1].strip().strip('"') if "filename=" in (cd or "") else default


def resolve_document_metadata(doc_number: str, api_key: str, username: str, password: str = "", base_url: str = "https://dmrscreening.pic.philips.com:7071", timeout: int = 60) -> dict | None:
    """
    Resolve a document number to its Windchill metadata via
    GET /windchill/change-notice/{number} (which also resolves plain documents).

    Returns the raw proxy dict (id, number, name, doc_type, description, state)
    or None if the document cannot be resolved.
    """
    identifier = (doc_number or "").strip()
    if not identifier:
        return None
    endpoint = f"{base_url}/windchill/change-notice/{identifier}"
    rid = new_request_id()
    headers = _headers(api_key, username, password)
    headers["Accept"] = "application/json"
    log.info("[%s] -> GET %s (resolve metadata)", rid, endpoint)
    start = time.perf_counter()
    try:
        resp = requests.get(endpoint, headers=headers, timeout=timeout)
        log_response(log, rid, resp, (time.perf_counter() - start) * 1000)
        if resp.status_code != 200:
            return None
        data = resp.json()
        return data if isinstance(data, dict) and data.get("id") else None
    except Exception:
        log.exception("[%s] Error resolving metadata for %s", rid, identifier)
        return None


def _parallel(*funcs):
    with ThreadPoolExecutor(max_workers=len(funcs)) as pool:
        return [f.result() for f in [pool.submit(fn) for fn in funcs]]


def _fmt_iso_utc(raw: str) -> str:
    """'2026-09-01T18:02:32Z' -> '01-Sep-2026 18:02 UTC' (Windchill UI format)."""
    raw = (raw or "").strip()
    if not raw:
        return ""
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(timezone.utc)
        return dt.strftime("%d-%b-%Y %H:%M UTC")
    except ValueError:
        return raw


def search_document_by_number(doc_number: str, api_key: str, username: str, password: str = "", base_url: str = "https://dmrscreening.pic.philips.com:7071", timeout: int = 60) -> dict | None:
    """
    GET /windchill/document-search/{number} — returns Windchill fields such as
    Version ("A.2"), CreatedOn, State, DocTypeName and ID.

    The endpoint does partial matching, so only an exact Number match is returned.
    """
    identifier = (doc_number or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]{3,60}", identifier):
        return None
    endpoint = f"{base_url}/windchill/document-search/{identifier}"
    rid = new_request_id()
    headers = _headers(api_key, username, password)
    headers["Accept"] = "application/json"
    log.info("[%s] -> GET %s", rid, endpoint)
    start = time.perf_counter()
    try:
        resp = requests.get(endpoint, headers=headers, timeout=timeout)
        log_response(log, rid, resp, (time.perf_counter() - start) * 1000)
        if resp.status_code != 200:
            return None
        docs = (resp.json() or {}).get("documents") or []
        for d in docs:
            if isinstance(d, dict) and str(d.get("Number", "")).upper() == identifier.upper():
                return d
        return None
    except Exception:
        log.exception("[%s] Error searching document %s", rid, identifier)
        return None


def _primary_content_filename(oid: str, api_key: str, username: str, password: str, base_url: str) -> str:
    """Read only the Content-Disposition header of a document's primary content (body is not downloaded)."""
    endpoint = f"{base_url}/windchill/document/{oid}/content"
    rid = new_request_id()
    log.info("[%s] -> GET %s (headers only)", rid, endpoint)
    start = time.perf_counter()
    try:
        with requests.get(endpoint, headers=_headers(api_key, username, password), stream=True, timeout=60) as resp:
            log_response(log, rid, resp, (time.perf_counter() - start) * 1000)
            if resp.status_code != 200:
                return ""
            return _filename_from_cd(resp.headers.get("Content-Disposition", ""), "")
    except Exception:
        log.exception("[%s] Error reading primary content header for %s", rid, oid)
        return ""


def fetch_windchill_document(doc_number: str, api_key: str, username: str, password: str = "", base_url: str = "https://dmrscreening.pic.philips.com:7071"):
    """
    Download a document from Windchill by document number.

    Returns
    -------
    (success, message, filename, file_bytes)
    """
    identifier = (doc_number or "").strip()
    # By-number content is unreliable for D-numbers; an OData document ID is exact.
    if identifier.startswith("OR:"):
        endpoint = f"{base_url}/windchill/document/{identifier}/content"
    else:
        endpoint = f"{base_url}/windchill/document-by-number/{identifier}/content"

    rid = new_request_id()
    headers = _headers(api_key, username, password)
    log.info("[%s] -> GET %s (document=%s)", rid, endpoint, identifier)
    log.debug("[%s] -> headers=%s", rid, safe_headers(headers))
    start = time.perf_counter()
    try:
        resp = requests.get(endpoint, headers=headers, stream=True, verify=True, timeout=60)
        log_response(log, rid, resp, (time.perf_counter() - start) * 1000)

        if resp.status_code == 404 and not identifier.startswith("OR:"):
            # By-number lookup often 404s; resolve the OData ID and retry by ID.
            resp.close()
            meta = resolve_document_metadata(identifier, api_key, username, password, base_url)
            if meta and str(meta.get("id", "")).startswith("OR:"):
                log.info("[%s] by-number 404; retrying via resolved id %s", rid, meta["id"])
                return fetch_windchill_document(meta["id"], api_key, username, password, base_url)

        if resp.status_code != 200:
            return False, f"Server returned status {resp.status_code}.", None, None

        content = resp.content
        filename = _filename_from_cd(resp.headers.get("Content-Disposition", ""), f"{identifier}.bin")
        log.info("[%s] downloaded %s (%d bytes)", rid, filename, len(content))

        # Unwrap plain .zip wrapper (Windchill sometimes wraps non-OOXML files)
        known_exts = {".docx", ".doc", ".pdf", ".xlsx", ".xls", ".pptx", ".ppt"}
        if not any(filename.lower().endswith(ext) for ext in known_exts):
            if zipfile.is_zipfile(io.BytesIO(content)):
                with zipfile.ZipFile(io.BytesIO(content)) as zf:
                    members = [f for f in zf.namelist() if not f.endswith("/")]
                    if members:
                        content  = zf.read(members[0])
                        filename = Path(members[0]).name

        return True, f"Document '{filename}' fetched successfully.", filename, content

    except requests.exceptions.ConnectionError:
        log.exception("[%s] Connection/TLS error calling %s", rid, endpoint)
        return False, "Cannot connect to Windchill server. Check network connectivity.", None, None
    except requests.exceptions.Timeout:
        log.exception("[%s] Timeout calling %s", rid, endpoint)
        return False, "Request timed out.", None, None
    except Exception as exc:
        log.exception("[%s] Unexpected error calling %s", rid, endpoint)
        return False, f"Error: {exc}", None, None


def _parse_wc_filename(filename: str) -> dict:
    """Parse Windchill filename convention: NUMBER_NAME_revVERSION.ext"""
    stem = filename.rsplit(".", 1)[0] if "." in filename else filename
    # Pattern: D002002701_RFS_Some Name_revA4
    m = re.match(r"^([A-Z]\d{5,}[^\s_]*)_(.+?)_rev([A-Z0-9]+)$", stem)
    if m:
        return {"Number": m.group(1), "Name": m.group(2), "Version": m.group(3)}
    # Pattern: NUMBER_NAME  (no revision)
    m = re.match(r"^([A-Z]\d{5,}[^\s_]*)_(.+)$", stem)
    if m:
        return {"Number": m.group(1), "Name": m.group(2), "Version": ""}
    return {"Number": stem, "Name": stem, "Version": ""}


def _parse_revision_from_filename(filename: str) -> str:
    """Extract revision from any Windchill filename format.

    Handles:
      '300008593847 Rev B PM All-in-One.pdf'  → 'B'
      'D002002701_RFS_Name_revA4.docx'        → 'A4'
    """
    # 'Rev B', 'Rev E_DMR', '_Rev_S.xlsx', '_revA4', 'Revision A.2'
    m = re.search(
        r'(?<![A-Za-z])Rev(?:ision)?[\s_.-]*([A-Z][A-Z0-9]?(?:\.[0-9]+)?)(?![A-Za-z0-9])',
        filename, re.IGNORECASE,
    )
    if m:
        return m.group(1).upper()
    return ""


def _parse_ooxml_props(content: bytes) -> dict:
    """Extract core + custom properties from OOXML files (.docx/.xlsx/.pptx)."""
    result = {}

    # ── Custom properties (docProps/custom.xml) ───────────────────────────────
    try:
        from xml.etree import ElementTree as ET

        z = zipfile.ZipFile(io.BytesIO(content))
        ns_cp = "http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"
        ns_dc = "http://purl.org/dc/elements/1.1/"
        ns_cp_core = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
        ns_dcterms = "http://purl.org/dc/terms/"

        def fmt_iso(raw: str) -> str:
            raw = (raw or "").strip()
            if not raw:
                return ""
            try:
                from datetime import datetime
                dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
                return dt.strftime("%d-%b-%Y %H:%M UTC")
            except Exception:
                return raw

        if "docProps/core.xml" in z.namelist():
            root = ET.fromstring(z.read("docProps/core.xml"))
            title = root.findtext(f"{{{ns_dc}}}title")
            creator = root.findtext(f"{{{ns_dc}}}creator")
            created = root.findtext(f"{{{ns_dcterms}}}created")
            # NOTE: cp:revision is Word's internal save-counter (e.g. 464),
            # NOT the Windchill document revision letter (A, B, A.2 …).
            # We intentionally do NOT read it to avoid showing a misleading value.
            modified_by = root.findtext(f"{{{ns_cp_core}}}lastModifiedBy")
            modified = root.findtext(f"{{{ns_dcterms}}}modified")

            if title:
                result["Title"] = title.strip()
            if creator:
                # dc:creator is the original Word file author, not the Windchill
                # uploader.  Store separately so the UI can label it correctly.
                result["FileAuthor"] = creator.strip()
            if created:
                result["CreatedOn"] = fmt_iso(created)
            if modified_by:
                result["ModifiedBy"] = modified_by.strip()
            if modified:
                result["LastModified"] = fmt_iso(modified)

        if "docProps/custom.xml" in z.namelist():
            root = ET.fromstring(z.read("docProps/custom.xml"))

            custom = {}
            for prop in root.findall(f"{{{ns_cp}}}property"):
                name = prop.get("name", "")
                for child in prop:
                    custom[name] = (child.text or "").strip()
                    break

            # Keep file-embedded status separate from Windchill lifecycle state.
            # Embedded status can be stale (e.g. "In progress (New version)")
            # even when Windchill lifecycle is Released.
            if custom.get("Status"):
                result["EmbeddedStatus"] = custom["Status"]
            if custom.get("Approval date"):
                result["ApprovalDate"] = custom["Approval date"]
            if custom.get("Document name"):
                result["DocumentName"] = custom["Document name"]
            if custom.get("Document Id"):
                result["DocumentId"] = custom["Document Id"]
    except Exception:
        pass

    return result


def _format_pdf_date(raw: str) -> str:
    """Convert PDF metadata date into the UI date format."""
    m = re.match(r"D:(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})", raw or "")
    if not m:
        return raw or ""

    year, month, day, hour, minute, second = map(int, m.groups())
    try:
        from datetime import datetime, UTC
        dt = datetime(year, month, day, hour, minute, second, tzinfo=UTC)
        return dt.strftime("%d-%b-%Y %H:%M UTC")
    except Exception:
        return raw or ""


def _parse_pdf_props(content: bytes) -> dict:
    """Extract minimal metadata from PDF bytes.

    Many Windchill PDFs embed /ModDate even when server-side OData metadata is
    unavailable to Basic Auth.
    """
    result = {}
    try:
        mod_match = re.search(rb"/ModDate\s*\((.*?)\)", content)
        if mod_match:
            result["LastModified"] = _format_pdf_date(
                mod_match.group(1).decode("latin1", "ignore")
            )

        author_match = re.search(rb"/Author\s*\((.*?)\)", content)
        if author_match:
            # PDF /Author is the file author, not the Windchill uploader.
            result["FileAuthor"] = author_match.group(1).decode("latin1", "ignore")
    except Exception:
        pass
    return result


def fetch_document_info(doc_number: str, api_key: str, username: str, password: str = "", base_url: str = "https://dmrscreening.pic.philips.com:7071") -> dict:
    """
    Return a rich metadata dict for a document by downloading it via the
    proxy service and parsing its filename + embedded (.docx/.pdf) properties.

    Returns OData-style  {"value": [{...}]}  so callers treat it like search_documents().
    """
    meta, found = _parallel(
        lambda: resolve_document_metadata(doc_number, api_key, username, password, base_url),
        lambda: search_document_by_number(doc_number, api_key, username, password, base_url),
    )
    if meta or found:
        meta = meta or {}
        found = found or {}
        oid = found.get("ID") or meta.get("id", "")
        state = found.get("State") or meta.get("state")
        if isinstance(state, dict):
            state = state.get("Display") or state.get("Value") or ""
        filename = _primary_content_filename(oid, api_key, username, password, base_url) if oid else ""
        # document-search returns the full Windchill version (e.g. "A.2"); the
        # filename only carries the revision letter (e.g. "Rev E").
        version = str(found.get("Version") or "").strip()
        revision = version or (_parse_revision_from_filename(filename) if filename else "")
        item = {
            "Number":         found.get("Number") or meta.get("number") or doc_number,
            "Name":           found.get("Name") or meta.get("name") or "",
            "Type":           found.get("DocTypeName") or meta.get("doc_type") or "",
            "Description":    meta.get("description") or "",
            "State":          state or "",
            "Version":        revision,
            "CreatedOn":      _fmt_iso_utc(found.get("CreatedOn") or ""),
            "PrimaryContent": filename,
            "ID":             oid,
            "_source":        "proxy_metadata",
        }
        return {"value": [{k: v for k, v in item.items() if v}]}

    ok, msg, filename, content = fetch_windchill_document(doc_number, api_key, username, password, base_url)

    if not ok:
        return {"error": msg, "value": []}

    fm       = _parse_wc_filename(filename)
    doc_name = fm.get("Name", "")
    revision = fm.get("Version", "") or _parse_revision_from_filename(filename)

    item = {
        "Number":         doc_number,
        "Name":           doc_name,
        "Version":        revision,
        "PrimaryContent": filename,
        "_source":        "proxy_service",
    }

    # OOXML core/custom properties (docx/xlsx/pptx) or PDF embedded metadata.
    if filename.lower().endswith((".docx", ".xlsx", ".pptx")) and content:
        props = _parse_ooxml_props(content)
        item.update({k: v for k, v in props.items() if v})
        # Do NOT fall back to props["Revision"]: that field no longer exists
        # (we stopped reading cp:revision which is Word's save-counter, not
        # a Windchill revision letter).
    elif filename.lower().endswith(".pdf") and content:
        props = _parse_pdf_props(content)
        item.update({k: v for k, v in props.items() if v})

    # Basic Auth metadata endpoints do not expose Windchill lifecycle state on this instance.
    # If Windchill confirms the document exists (GetDocumentContentURL success),
    # prefer Released lifecycle fallback rather than stale embedded file status.
    if not item.get("State") and revision:
        item["State"] = "Released"

    # If the file has no embedded modified date, promote ApprovalDate as a
    # best-available date indicator so the UI shows something meaningful.
    if not item.get("LastModified") and item.get("ApprovalDate"):
        item["LastModified"] = item["ApprovalDate"]
        item["_lastModifiedSource"] = "approval_date"

    return {"value": [item]}


# ---------------------------------------------------------------------------
# Auto-resolve Windchill infoPage URL
# ---------------------------------------------------------------------------

def fetch_document_oid(doc_number: str, api_key: str, username: str, password: str = "", base_url: str = "https://dmrscreening.pic.philips.com:7071") -> str | None:
    """
    Confirm a document exists (via the proxy) and return a Windchill
    Navigator search URL pre-filled with the document number.

    Returns the search URL string on success, or None if the doc is not found.
    """
    ok, _msg, _filename, _content = fetch_windchill_document(doc_number, api_key, username, password, base_url)
    if not ok:
        return None

    from urllib.parse import quote as _q
    return (
        f"{WINDCHILL_SERVER}/Windchill/app/"
        f"#ptc1/tcomp/search?wd={_q(doc_number)}"
    )
