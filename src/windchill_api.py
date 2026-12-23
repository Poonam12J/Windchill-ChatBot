"""
windchill_api.py
----------------
Windchill helpers — Part Search and Document retrieval via the
"dmrscreening" Windchill proxy service (see WINDCHILL_API_ENDPOINTS.md).

The proxy exposes plain JSON endpoints keyed by 12NC part number (instead of
raw OData + internal object IDs) and handles Azure AD SSO internally, so
these functions no longer need to speak OData/Atom XML.
"""
import base64
import re
import time
from concurrent.futures import ThreadPoolExecutor

import requests

from src.logger import get_logger, new_request_id, safe_headers, log_response

log = get_logger("windchill_api")


# ---------------------------------------------------------------------------
# Auth & HTTP helpers
# ---------------------------------------------------------------------------

def _headers(api_key: str, username: str, password: str = "") -> dict:
    token = base64.b64encode(f"{username}:{password}".encode()).decode()
    return {
        "X-API-Key":     api_key,
        "Authorization": f"Basic {token}",
        "Accept":        "application/json",
    }


def _get(url: str, api_key: str, username: str, password: str, timeout: int) -> dict:
    """GET the proxy service and return parsed JSON, or an error dict."""
    rid = new_request_id()
    headers = _headers(api_key, username, password)
    log.info("[%s] -> GET %s (timeout=%ss)", rid, url, timeout)
    log.debug("[%s] -> headers=%s", rid, safe_headers(headers))
    start = time.perf_counter()
    try:
        resp = requests.get(url, headers=headers, timeout=timeout)
        elapsed = (time.perf_counter() - start) * 1000
        log_response(log, rid, resp, elapsed)

        if resp.status_code == 200:
            try:
                return resp.json()
            except Exception:
                log.error("[%s] 200 response is not JSON (content-type=%s): %s", rid,
                          resp.headers.get("content-type"), resp.text[:500])
                return {"error": "Windchill proxy returned an unexpected response format.", "value": []}

        detail = ""
        try:
            detail = resp.json().get("detail", "")
        except Exception:
            pass

        messages = {
            401: "Authentication failed (401) — check the API key/username.",
            403: "Access denied (403) — this API key may not be allowlisted for this username.",
            404: "Not found (404).",
            429: "Rate limited (429) — try again shortly.",
            503: "Windchill/PDM is currently unreachable (503).",
        }
        msg = messages.get(resp.status_code, f"HTTP {resp.status_code}")
        if detail:
            msg = f"{msg} {detail}"
        log.warning("[%s] returning error to caller: %s", rid, msg)
        return {"error": msg, "value": []}

    except requests.exceptions.SSLError:
        log.exception("[%s] TLS/SSL error calling %s - the internal Philips CA is probably not trusted "
                      "by this Python (check 'TLS trust' line at startup / truststore installed)", rid, url)
        return {"error": "TLS certificate verification failed for the Windchill proxy. See logs/windchill_chatbot.log.", "value": []}
    except requests.exceptions.ConnectionError:
        log.exception("[%s] Connection error calling %s", rid, url)
        return {"error": "Cannot connect to the Windchill proxy service. Check network connectivity.", "value": []}
    except requests.exceptions.Timeout:
        log.exception("[%s] Timeout after %ss calling %s", rid, timeout, url)
        return {"error": "Request timed out. Try again later.", "value": []}
    except Exception as exc:
        log.exception("[%s] Unexpected error calling %s", rid, url)
        return {"error": str(exc), "value": []}


def _as_list_result(result) -> dict:
    """Normalize a proxy response into the OData-style {"value": [...]} shape.

    The proxy wraps result lists under keys such as ``documents``/``uses``/
    ``versions`` (e.g. ``{"twelve_nc": ..., "documents": [...], "count": N}``);
    those are unwrapped here.
    """
    if isinstance(result, dict) and "error" in result:
        return result
    if isinstance(result, list):
        return {"value": result}
    if isinstance(result, dict):
        for key in ("value", "documents", "uses", "versions", "parts", "items",
                    "results", "alternates", "substitutes", "attachments",
                    "references", "sub_parts"):
            if isinstance(result.get(key), list):
                return {"value": result[key]}
        return {"value": [result]} if result else {"value": []}
    return {"value": [result]} if result else {"value": []}


def _disp(value):
    """Flatten a Windchill enum object / list into a plain display string."""
    if isinstance(value, dict):
        return value.get("Display") or value.get("Value") or ""
    if isinstance(value, list):
        return ", ".join(str(_disp(v)) for v in value if _disp(v) not in ("", None))
    return "" if value is None else value


# ---------------------------------------------------------------------------
# Public API functions
# ---------------------------------------------------------------------------

def search_parts(
    part_number: str,
    base_url: str,
    api_key: str,
    username: str,
    password: str = "",
    timeout: int = 30,
    view: str = "",
) -> dict:
    """Look up a part's fields by 12NC via GET /windchill/fields/{twelve_nc}."""
    selected_view = (view or "Design").strip()
    if selected_view.lower() in ("manufacturing", "nl92"):
        versions = _get(f"{base_url}/windchill/versions/{part_number}", api_key, username, password, timeout)
        if isinstance(versions, dict) and "error" in versions:
            return versions
        candidates = _as_list_result(versions).get("value", [])
        matching = [
            item for item in candidates
            if isinstance(item, dict)
            and str(_disp(item.get("View"))).lower() == selected_view.lower()
        ]
        if not matching:
            return {"value": []}
        result = max(
            matching,
            key=lambda item: str(item.get("LastModified") or item.get("CreatedOn") or ""),
        )
    else:
        result = _get(f"{base_url}/windchill/fields/{part_number}", api_key, username, password, timeout)
    if isinstance(result, dict) and "error" in result:
        return result

    # The proxy nests part attributes under a "fields" key; flatten them so the
    # UI can read Name/State/Version/etc. directly.
    record = {}
    if isinstance(result, dict):
        if result.get("found") is False:
            return {"value": []}
        inner = result.get("fields")
        if isinstance(inner, dict):
            record.update(inner)
        for key, val in result.items():
            if key != "fields":
                record.setdefault(key, val)
    for key in ("State", "Version", "Revision", "View", "Maturity", "Source", "AssemblyMode"):
        if key in record:
            record[key] = _disp(record[key])
    record.setdefault("Number", part_number)
    # The proxy is keyed by 12NC directly, so the 12NC doubles as the "ID"
    # used by downstream lookups (documents/bom/where-used/versions).
    record["ID"] = part_number
    record.setdefault("View", selected_view)
    return {"value": [record]}


def search_supplier_parts(
    part_number: str,
    base_url: str,
    api_key: str,
    username: str,
    password: str = "",
    timeout: int = 30,
) -> dict:
    """Supplier/ManufacturerPart search has no equivalent on the proxy service."""
    return {"error": "Supplier/AML part search is not available via the Windchill proxy service.", "value": []}


def get_part_aml(part_id: str, base_url: str, api_key: str, username: str, password: str = "", timeout: int = 30) -> dict:
    """Best-effort AML / sourcing info derived from the /fields payload.

    The gateway does not expose Windchill's SUMA/AXL AML/AVL table (Manufacturer
    Part Number, Vendor, Sourcing Status, etc.) via any endpoint. We surface
    whatever sourcing hints ARE in /fields (Source, OEMPartSourcingStatus,
    ApprovedManufacturers) so the UI can show something useful, and return a
    ``note`` explaining what's missing.
    """
    fields_resp = _get(f"{base_url}/windchill/fields/{part_id}", api_key, username, password, timeout)
    if isinstance(fields_resp, dict) and "error" in fields_resp:
        return fields_resp
    fields = (fields_resp or {}).get("fields", {}) if isinstance(fields_resp, dict) else {}

    source = _disp(fields.get("Source"))
    oem_raw = (fields.get("OEMPartSourcingStatus") or "").strip()
    approved_raw = (fields.get("ApprovedManufacturers") or "").strip()

    sourcing_context = {}
    if oem_raw:
        for chunk in oem_raw.split(";"):
            if "=" in chunk:
                key, _, val = chunk.partition("=")
                sourcing_context[key.strip()] = val.strip()

    return {
        "value": [],
        "source": source,
        "sourcing_context": sourcing_context,
        "approved_manufacturers_raw": approved_raw,
        "note": (
            "The Windchill API gateway does not expose the AML/AVL "
            "(Manufacturer Part Number, Vendor, Sourcing Status) table for parts. "
            "Only the summary sourcing fields above are available."
        ),
    }


def _document_state(base_url: str, number: str, api_key: str, username: str, password: str, timeout: int) -> str:
    """Best-effort document lifecycle state via the change-notice endpoint (accepts a document number)."""
    if not number:
        return ""
    r = _get(f"{base_url}/windchill/change-notice/{number}", api_key, username, password, timeout)
    if isinstance(r, dict) and "error" not in r:
        return _disp(r.get("state"))
    return ""


def get_part_documents(part_id: str, base_url: str, api_key: str, username: str, password: str = "", timeout: int = 30) -> dict:
    """Documents linked to a part — GET /windchill/documents/{twelve_nc}.

    Each document is enriched with its lifecycle State (fetched per-document via
    the change-notice endpoint, which also resolves plain documents).
    """
    result = _as_list_result(_get(f"{base_url}/windchill/documents/{part_id}", api_key, username, password, timeout))
    if "error" in result:
        return result
    docs = []
    for d in result.get("value", []):
        if not isinstance(d, dict):
            continue
        docs.append({
            "Number": d.get("number") or d.get("Number") or "",
            "Name": d.get("name") or d.get("Name") or "",
            "Type": d.get("doc_type") or "",
            "Source": d.get("source") or "",
            "ID": d.get("id") or d.get("ID") or "",
            "Description": d.get("description") or "",
        })

    def _add_state(doc):
        doc["State"] = _document_state(base_url, doc.get("Number"), api_key, username, password, timeout)
        return doc

    if docs:
        with ThreadPoolExecutor(max_workers=min(8, len(docs))) as pool:
            docs = list(pool.map(_add_state, docs))
    return {"value": docs}


def get_part_bom(part_id: str, base_url: str, api_key: str, username: str, password: str = "", timeout: int = 30) -> dict:
    """Direct sub-parts (BOM/Uses, one level) — GET /windchill/uses/{twelve_nc}.

    The proxy returns usage-link attributes (find/line number, quantity, unit);
    it does not resolve the child part's number/name.
    """
    result = _as_list_result(_get(f"{base_url}/windchill/uses/{part_id}", api_key, username, password, timeout))
    if "error" in result:
        return result
    items = []
    for u in result.get("value", []):
        if not isinstance(u, dict):
            continue
        items.append({
            "FindNumber": u.get("FindNumber") or "",
            "LineNumber": "" if u.get("LineNumber") is None else u.get("LineNumber"),
            "Quantity": _disp(u.get("Quantity")),
            "Unit": _disp(u.get("Unit")),
            "TraceCode": _disp(u.get("TraceCode")),
            "Type": u.get("ObjectType") or "",
            "ID": u.get("ID") or "",
        })
    return {"value": items}


def get_where_used(part_id: str, base_url: str, api_key: str, username: str, password: str = "", timeout: int = 30) -> dict:
    """Top-level system(s) that use this part — GET /windchill/where-used/{twelve_nc}."""
    result = _get(f"{base_url}/windchill/where-used/{part_id}", api_key, username, password, timeout)
    if isinstance(result, dict) and "error" in result:
        return result
    systems = result.get("systems") if isinstance(result, dict) else None
    if isinstance(systems, str):
        return {"value": [{"System": s.strip()} for s in re.split(r"[;\n]", systems) if s.strip()]}
    if isinstance(systems, list):
        return {"value": [{"System": _disp(s)} for s in systems if _disp(s)]}
    return _as_list_result(result)


def get_part_versions(part_id: str, base_url: str, api_key: str, username: str, password: str = "", timeout: int = 30) -> dict:
    """Version history — GET /windchill/versions/{twelve_nc}."""
    result = _as_list_result(_get(f"{base_url}/windchill/versions/{part_id}", api_key, username, password, timeout))
    if "error" in result:
        return result
    out = []
    for v in result.get("value", []):
        if not isinstance(v, dict):
            continue
        item = dict(v)
        for key in ("State", "Version", "Revision", "AssemblyMode", "Maturity", "Source"):
            if key in item:
                item[key] = _disp(item[key])
        out.append(item)
    return {"value": out}


def search_documents(doc_number: str, base_url: str, api_key: str, username: str, password: str = "", timeout: int = 30) -> dict:
    """The proxy has no generic document-metadata-by-number search endpoint.

    Callers should fall back to ``doc_fetch.fetch_document_info`` (which uses
    ``/windchill/document-by-number/{document_number}/content``).
    """
    return {"error": "Document metadata search by number is not supported by the Windchill proxy service.", "value": []}


def check_windchill_connection(base_url: str, api_key: str, username: str, password: str = "", timeout: int = 10) -> dict:
    """Quick connectivity/credential check — GET /auth/whoami."""
    log.info("Connection check: GET %s/auth/whoami as %s", base_url, username)
    result = _get(f"{base_url}/auth/whoami", api_key, username, password, timeout)
    if isinstance(result, dict) and "error" in result:
        log.error("Connection check FAILED: %s", result["error"])
        return {"connected": False, "reason": result["error"]}
    log.info("Connection check whoami payload: %s", result)
    if isinstance(result, dict) and result.get("authenticated"):
        return {"connected": True, "reason": f"OK ({result.get('username', username)})"}
    log.error("Connection check: proxy answered 200 but authenticated is not true")
    return {"connected": False, "reason": "Not authenticated."}

