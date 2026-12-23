"""
wc_config.py
------------
Windchill connection configuration for the chatbot.

Calls go through the "dmrscreening" Windchill proxy service rather than
Windchill OData directly (see WINDCHILL_API_ENDPOINTS.md). The proxy handles
Azure AD SSO internally and is authorized via an API key, so the Windchill
account password is no longer required.

Credential lookup order:
  1. Environment variables already set
  2. .env in the chatbot root directory
  3. .env in windchill_plm 3/windchill_plm/ (shared project)
"""
import os
import sys

from src.logger import get_logger, describe_credentials

log = get_logger("config")

# The proxy uses an internal Philips CA. Route TLS verification through the OS
# trust store (which trusts that CA) instead of certifi, keeping verification on.
try:
    import truststore
    truststore.inject_into_ssl()
    TRUSTSTORE_STATUS = "injected (OS certificate store)"
except Exception as _exc:
    TRUSTSTORE_STATUS = f"NOT injected ({type(_exc).__name__}: {_exc}) - TLS will use certifi and may fail on the internal Philips CA"

# Root of the chatbot project (parent of this src/ folder)
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_WC_KEYS = ("WC_PROXY_BASE_URL", "WC_API_KEY", "WC_USERNAME", "WC_PASSWORD", "WC_TIMEOUT")
# Where each WC_* value came from - logged so a stale/shadowing value is easy to spot.
CONFIG_SOURCES = {k: "process environment" for k in _WC_KEYS if k in os.environ}


def _load_env(path: str) -> None:
    """Load key=value pairs from a .env file into os.environ (no-override)."""
    if not os.path.exists(path):
        log.debug(".env not found: %s", path)
        return
    applied, shadowed = [], []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip().lstrip("\ufeff")
            if key in os.environ:
                shadowed.append(key)
            else:
                applied.append(key)
                CONFIG_SOURCES.setdefault(key, path)
            os.environ.setdefault(key, value.strip())
    log.info(".env loaded: %s | applied=%s | ignored (already set elsewhere)=%s", path, applied, shadowed)


# Try local .env first, then shared windchill_plm .env
_load_env(os.path.join(BASE_DIR, ".env"))
_load_env(os.path.join(BASE_DIR, "windchill_plm 3", "windchill_plm", ".env"))

# ── Proxy service ────────────────────────────────────────────────────────────
API_BASE_URL = os.getenv("WC_PROXY_BASE_URL", "https://dmrscreening.pic.philips.com:7071")
API_KEY      = os.getenv("WC_API_KEY", "")

# ── Credentials ──────────────────────────────────────────────────────────────
# Password is optional for the proxy — only the API key + allowlisted
# username are checked. Leave WC_PASSWORD unset unless the proxy admin says
# otherwise.
USERNAME = os.getenv("WC_USERNAME", "")
PASSWORD = os.getenv("WC_PASSWORD", "")
TIMEOUT  = int(os.getenv("WC_TIMEOUT", "60"))

MISSING_CREDS = not (API_KEY and USERNAME)

log.info("Python: %s (%s)", sys.executable, sys.version.split()[0])
log.info("TLS trust: %s", TRUSTSTORE_STATUS)
log.info("Proxy base URL: %s | timeout=%ss", API_BASE_URL, TIMEOUT)
log.info("Config sources: %s", {k: CONFIG_SOURCES.get(k, "default/unset") for k in _WC_KEYS})
log.info("Credentials: %s", describe_credentials(API_KEY, USERNAME, PASSWORD))
if MISSING_CREDS:
    log.error("MISSING_CREDS: WC_API_KEY and/or WC_USERNAME are empty - all Windchill routes will return 503")
