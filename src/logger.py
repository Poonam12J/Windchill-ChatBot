"""
logger.py
---------
Central logging setup for the Windchill chatbot.

* Console handler  - level from LOG_LEVEL (default INFO)
* Rotating file    - logs/windchill_chatbot.log, always DEBUG (5 MB x 5 files)

Secrets (API key, password, Authorization header) are never written in clear
text: they are reported as length + short SHA-256 fingerprint so you can tell
whether two runs used the same value without exposing it.
"""
import base64
import hashlib
import logging
import os
import sys
import threading
import uuid
from logging.handlers import RotatingFileHandler

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_DIR = os.getenv("LOG_DIR") or os.path.join(BASE_DIR, "logs")
LOG_FILE = os.path.join(LOG_DIR, "windchill_chatbot.log")
ROOT_NAME = "wcbot"

_configured = False
_lock = threading.Lock()


def _setup() -> None:
    global _configured
    with _lock:
        if _configured:
            return
        root = logging.getLogger(ROOT_NAME)
        root.setLevel(logging.DEBUG)
        root.propagate = False

        fmt = logging.Formatter(
            "%(asctime)s.%(msecs)03d | %(levelname)-7s | %(name)s | %(threadName)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )

        console = logging.StreamHandler(sys.stdout)
        console.setLevel(os.getenv("LOG_LEVEL", "INFO").upper())
        console.setFormatter(fmt)
        root.addHandler(console)

        try:
            os.makedirs(LOG_DIR, exist_ok=True)
            fh = RotatingFileHandler(LOG_FILE, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8")
            fh.setLevel(logging.DEBUG)
            fh.setFormatter(fmt)
            root.addHandler(fh)
        except OSError as exc:
            root.warning("File logging disabled - cannot write %s: %s", LOG_FILE, exc)

        _configured = True
        root.info("Logging initialised (console=%s, file=%s)", logging.getLevelName(console.level), LOG_FILE)


def get_logger(name: str) -> logging.Logger:
    _setup()
    return logging.getLogger(f"{ROOT_NAME}.{name}")


def new_request_id() -> str:
    return uuid.uuid4().hex[:8]


# ---------------------------------------------------------------------------
# Secret-safe descriptions
# ---------------------------------------------------------------------------

def fingerprint(value: str) -> str:
    if not value:
        return "-"
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:8]


def mask(value: str, show: int = 2) -> str:
    """'abcdef123' -> 'ab*****23 (len=9, sha=1a2b3c4d)'."""
    if not value:
        return "<empty>"
    if show <= 0 or len(value) <= show * 2:
        shown = "*" * min(len(value), 8)
    else:
        shown = value[:show] + "*" * (len(value) - show * 2) + value[-show:]
    return f"{shown} (len={len(value)}, sha={fingerprint(value)})"


def value_issues(value: str) -> list:
    """Detect common copy/paste problems that break authentication."""
    issues = []
    if not value:
        return issues
    if value != value.strip():
        issues.append("leading/trailing whitespace")
    if value[:1] in ("'", '"') or value[-1:] in ("'", '"'):
        issues.append("wrapped in quotes")
    if any(ord(ch) > 127 for ch in value):
        issues.append("non-ASCII characters (Basic auth encoding may differ server-side)")
    if "\\" in value:
        issues.append("contains backslash")
    if "#" in value:
        issues.append("contains '#'")
    if any(ch in value for ch in "\r\n\t"):
        issues.append("contains control characters")
    if "\ufeff" in value:
        issues.append("contains BOM")
    return issues


def describe_credentials(api_key: str, username: str, password: str) -> dict:
    return {
        "username": username or "<empty>",
        "username_issues": value_issues(username) or "none",
        "username_is_email": "@" in (username or ""),
        "api_key": mask(api_key),
        "api_key_issues": value_issues(api_key) or "none",
        "password": mask(password, show=0) if password else "<empty>",
        "password_issues": value_issues(password) or "none",
    }


def safe_headers(headers: dict) -> dict:
    """Return a copy of request headers with secrets masked."""
    out = {}
    for key, val in (headers or {}).items():
        lk = key.lower()
        if lk == "authorization" and isinstance(val, str) and val.startswith("Basic "):
            try:
                user, _, pwd = base64.b64decode(val[6:]).decode("utf-8", "replace").partition(":")
                out[key] = f"Basic <user={user!r}, password={mask(pwd, show=0) if pwd else '<empty>'}>"
            except Exception:
                out[key] = "Basic <undecodable>"
        elif lk in ("authorization", "x-api-key", "cookie", "proxy-authorization"):
            out[key] = mask(str(val))
        else:
            out[key] = val
    return out


_RESPONSE_HEADERS_OF_INTEREST = (
    "content-type", "content-length", "content-disposition", "www-authenticate",
    "location", "server", "date", "x-request-id", "x-correlation-id",
    "x-ms-request-id", "request-id", "cf-ray", "retry-after", "set-cookie",
)


def safe_response_headers(headers) -> dict:
    out = {}
    for key in _RESPONSE_HEADERS_OF_INTEREST:
        if key in headers:
            val = headers.get(key)
            out[key] = "<redacted>" if key == "set-cookie" else val
    return out


def body_snippet(text: str, limit: int = 2000) -> str:
    if text is None:
        return ""
    text = text.replace("\r", " ").replace("\n", " ")
    return text if len(text) <= limit else text[:limit] + f"... [truncated, total {len(text)} chars]"


def log_response(log: logging.Logger, rid: str, resp, elapsed_ms: float, log_body_on_success: bool = False) -> None:
    """Log status, redirects, interesting headers and (for failures) the body."""
    for hop in getattr(resp, "history", []) or []:
        log.warning("[%s] Redirect %s -> %s (an SSO redirect here usually means the proxy did not accept the credentials)",
                    rid, hop.status_code, hop.headers.get("location"))
    level = logging.DEBUG if resp.status_code < 400 else logging.ERROR
    log.log(level, "[%s] <- HTTP %s %s in %.0f ms | final_url=%s | headers=%s",
            rid, resp.status_code, resp.reason, elapsed_ms, resp.url, safe_response_headers(resp.headers))
    if resp.status_code >= 400 or log_body_on_success:
        try:
            body = resp.text
        except Exception as exc:
            body = f"<unreadable body: {exc}>"
        log.log(level, "[%s] <- body: %s", rid, body_snippet(body))
    if resp.status_code == 401:
        log.error("[%s] 401 diagnosis: the proxy rejected the identity. Check (1) WC_API_KEY is the current key, "
                  "(2) WC_USERNAME is allowlisted for that key, (3) WC_PASSWORD is the current Windchill/SSO password "
                  "if the proxy forwards it, (4) the account is not locked / password not expired. "
                  "See the 'detail' in the body above.", rid)
