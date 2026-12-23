# Consuming the Windchill API Service from another project

This guide shows how to call this service's REST endpoints from **your own**
project's code (Python, curl, PowerShell, C#, JavaScript). It assumes the
service is already deployed and reachable at:

```
https://dmrscreening.pic.philips.com:7071
```

Interactive Swagger UI (browse/try every endpoint by hand) is at
`https://dmrscreening.pic.philips.com:7071/docs`.

---

## 1. Auth model — two credentials on every call

Every `/windchill/*`, `/pdm/*`, and `/auth/*` request needs **both** of these
headers. Missing/invalid either one returns `401` before anything else runs.

| Header | What it is | Who gives it to you |
|---|---|---|
| `X-API-Key` | Identifies *your project/component*. Gates whether your app may call this service at all. | Requested once from the service admin (or self-issued if you hold the admin token — see §2). |
| `Authorization: Basic base64(username:password)` | Identifies *who* is asking — checked against a local allowlist. **The password is optional** — see below. | Supplied by the person/service account running your code. |

- **PLM** (`/windchill/*`, `/auth/whoami`) — username is an email/UPN
  (`someone@philips.com`; the `@philips.com` suffix is auto-appended if you
  omit it).
- **PDM** (`/pdm/*`, `/auth/pdm/whoami`) — username is a bare numeric
  **Code1** (Philips employee ID, e.g. `320024872`) — not an email.
- The Admin API (`/admin/*`) uses a **separate, third** credential
  (`X-Admin-Token`) and is not meant to be called by regular consuming
  projects — only for provisioning API keys/users. See §2 and §8.

**You do not need to send your real Windchill/PDM password.** You are
identified/authorized purely by your API key + username being on the
service's allowlist. You can send an empty password (`-u someone@philips.com:`)
or any value — it makes no difference.

**Some API keys are restricted to specific username(s).** If yours is, only
those exact usernames may use it — any other username gets `403` on that
key even if it's separately allowlisted. Ask whoever gave you the key which
username(s) it's registered for.

There is no login/logout call — just send both headers on every request.

---

## 2. Get an API key

Ask whoever administers this service to issue you a key (they run this
once, and give you only the resulting `api_key` value):

```bash
curl -X POST https://dmrscreening.pic.philips.com:7071/admin/api-keys \
  -H "X-Admin-Token: <admin token>" \
  -H "Content-Type: application/json" \
  -d "{\"name\": \"my-project-name\"}"
```

Response (the plaintext key is shown **exactly once** — save it now, it
cannot be retrieved again, only revoked and reissued):

```json
{"status": "created", "name": "my-project-name", "api_key": "wsso_xxx..."}
```

Store this key in your project's secret store / environment variable
(e.g. `WINDCHILL_API_KEY`) — never commit it to source control.

---

## 3. Quick sanity check (`/auth/whoami`)

Before wiring up real calls, verify your API key + user credentials work:

```bash
curl https://dmrscreening.pic.philips.com:7071/auth/whoami \
  -H "X-API-Key: $WINDCHILL_API_KEY" \
  -u "someone@philips.com:"
```

```json
{"authenticated": true, "username": "someone@philips.com"}
```

For PDM:

```bash
curl https://dmrscreening.pic.philips.com:7071/auth/pdm/whoami \
  -H "X-API-Key: $WINDCHILL_API_KEY" \
  -u "320024872:"
```

---

## 4. Endpoint reference

Base URL for all paths below: `https://dmrscreening.pic.philips.com:7071`

### PLM (`/windchill/*`) — tag `PLM`

| Method | Path | Description |
|---|---|---|
| GET | `/windchill/fields/{twelve_nc}` | Latest Design-view fields for a 12NC. |
| GET | `/windchill/answers/{twelve_nc}` | Fields + computed questionnaire answers for a 12NC. |
| GET | `/windchill/where-used/{twelve_nc}` | Top-level system(s) a 12NC belongs to. |
| GET | `/windchill/documents/{twelve_nc}` | List documents (DescribedBy/References/CAD) linked to a 12NC. |
| GET | `/windchill/uses/{twelve_nc}` | Direct sub-parts (BOM/"Uses" tree, one level) of a 12NC's part. |
| GET | `/windchill/alternates/{twelve_nc}` | Alternate parts for a 12NC's part. |
| GET | `/windchill/substitutes/{twelve_nc}` | Substitute parts for a 12NC's part. |
| GET | `/windchill/versions/{twelve_nc}` | Version history entries for a 12NC's part. |
| GET | `/windchill/part-attachments/{twelve_nc}` | Attachments directly on a 12NC's part (distinct from a document's own attachments). |
| GET | `/windchill/documents/{twelve_nc}/download` | Download **all** linked documents as a single ZIP. |
| GET | `/windchill/document/{document_id}` | Get a document's metadata directly by ID. |
| GET | `/windchill/document/{document_id}/content` | Download one document's primary content file. |
| GET | `/windchill/document-by-number/{document_number}/content` | Download one document's primary content directly by its Number (no ID lookup needed). |
| GET | `/windchill/document/{document_id}/attachments` | List a document's attachments (metadata only). |
| GET | `/windchill/document/{document_id}/attachments/{attachment_id}/content` | Download one specific attachment. || GET | `/windchill/change-notice/{id}` | Get state, title, description of a ChangeNotice or Document. **Accepts both OData IDs and document numbers.** |
| GET | `/windchill/change-notice/{id}/references` | Get IDs of documents/changes referenced by a ChangeNotice. |
| GET | `/windchill/change-notice/{id}/references-with-state` | Get referenced objects with their states (recursive, up to 2 levels). **Recommended for full document info.** |
| GET | `/windchill/change-request/{id}` | Get state, title, description of a ChangeRequest or Document. **Accepts both OData IDs and document numbers.** |
| GET | `/windchill/change-request/{id}/references` | Get IDs of documents/changes referenced by a ChangeRequest. |
| GET | `/windchill/problem-report/{id}` | Get state, title, description of a ProblemReport or Document. **Accepts both OData IDs and document numbers.** |
| GET | `/windchill/problem-report/{id}/references` | Get IDs of documents/changes referenced by a ProblemReport. |
| GET | `/windchill/variance/{id}` | Get state, title, description of a Variance or Document. **Accepts both OData IDs and document numbers.** |
| GET | `/windchill/variance/{id}/references` | Get IDs of documents/changes referenced by a Variance. |
`{twelve_nc}` — a 12NC part number, e.g. `451220204002`.
`{document_id}` — a Windchill object ID, e.g. `OR:wt.doc.WTDocument:736097011`.
`{document_number}` — a document's Number (not its ID), e.g. `451213326544_120_003`.
`{id}` (Change Management) — **Accepts BOTH formats**: OData ID (e.g., `OR:wt.change2.WTChangeOrder2:261140`) **OR** document number (e.g., `D001544512`). Backend automatically detects and resolves.

### PDM (`/pdm/*`) — tag `PDM` (separate Windchill instance, Code1 auth only)

| Method | Path | Description |
|---|---|---|
| GET | `/pdm/part/{document_id}` | Identifying + material/treatment fields for a PDM part/document. |
| GET | `/pdm/part/{document_id}/sub-parts` | BOM ("Uses" tree) sub-parts of a buy-level part. |
| GET | `/pdm/part/{document_id}/drawing` | Download the part's engineering drawing PDF. |

`{document_id}` — a PDM part/document number, optionally with an extension
(e.g. `foo.prt`).

### Auth checks (`/auth/*`)

| Method | Path | Description |
|---|---|---|
| GET | `/auth/whoami` | Validate PLM credentials + allowlist membership. |
| GET | `/auth/pdm/whoami` | Validate PDM (Code1) credentials + allowlist membership. |

All responses are JSON except the `/download`, `/content`, and `/drawing`
endpoints, which stream binary content (`application/zip`, the document's
own MIME type, or `application/pdf`) with a `Content-Disposition: attachment`
header.

Error responses use standard FastAPI JSON: `{"detail": "..."}`, with status
codes `401` (bad API key/credentials), `404` (12NC/document/drawing not
found), `429` (rate-limited), `503` (PDM/Windchill unreachable).

### Change Management Response Examples

**ChangeNotice state** (`GET /windchill/change-notice/{id}`):
```json
{
  "id": "OR:wt.change2.WTChangeOrder2:261140",
  "number": "ECR-2024-0542",
  "state": "Released",
  "title": "Update connector specification",
  "description": "..."
}
```

**ChangeNotice with references** (`GET /windchill/change-notice/{id}/references`):
```json
{
  "id": "OR:wt.change2.WTChangeOrder2:261140",
  "number": "ECR-2024-0542",
  "state": "Released",
  "referenced_ids": [
    "OR:wt.doc.WTDocument:111",
    "OR:wt.change2.WTChangeIssue:222"
  ]
}
```

**ChangeNotice references with state** (`GET /windchill/change-notice/{id}/references-with-state`):
```json
{
  "id": "OR:wt.change2.WTChangeOrder2:261140",
  "number": "ECR-2024-0542",
  "state": "Released",
  "referenced_ids": [
    "OR:wt.doc.WTDocument:111",
    "OR:wt.change2.WTChangeIssue:222"
  ],
  "references_with_state": [
    {
      "id": "OR:wt.doc.WTDocument:111",
      "number": "DOC-001",
      "name": "Design Specification",
      "doc_type": "Design Specification",
      "type": "Document"
    },
    {
      "id": "OR:wt.change2.WTChangeIssue:222",
      "number": "PROB-2024-001",
      "state": "Submitted",
      "type": "ProblemReport"
    }
  ]
}
```

`{id}` — a Windchill OData object ID for a change management entity, e.g. `OR:wt.change2.WTChangeOrder2:261140` (ChangeNotice), `OR:wt.change2.WTChangeRequest2:123456` (ChangeRequest), `OR:wt.change2.WTChangeIssue:789012` (ProblemReport), or `OR:wt.change2.WTVariance:345678` (Variance).

---


## 5. Python example (`requests`)

```python
import os
import requests

BASE_URL = "https://dmrscreening.pic.philips.com:7071"
API_KEY = os.environ["WINDCHILL_API_KEY"]
USERNAME = os.environ["WINDCHILL_USERNAME"]   # email for PLM, Code1 for PDM
# Password is optional — leave WINDCHILL_PASSWORD unset/empty unless your
# admin tells you otherwise.
PASSWORD = os.environ.get("WINDCHILL_PASSWORD", "")

session = requests.Session()
session.headers.update({"X-API-Key": API_KEY})
session.auth = (USERNAME, PASSWORD)


def get_fields(twelve_nc: str) -> dict:
    resp = session.get(f"{BASE_URL}/windchill/fields/{twelve_nc}")
    resp.raise_for_status()
    return resp.json()


def download_all_documents(twelve_nc: str, out_path: str) -> None:
    resp = session.get(f"{BASE_URL}/windchill/documents/{twelve_nc}/download")
    resp.raise_for_status()
    with open(out_path, "wb") as f:
        f.write(resp.content)


if __name__ == "__main__":
    print(get_fields("451220204002"))
    download_all_documents("451220204002", "451220204002_documents.zip")
```

A small reusable client class, if you're calling many endpoints:

```python
import requests


class WindchillApiClient:
    def __init__(self, base_url: str, api_key: str, username: str, password: str = ""):
        self._base_url = base_url.rstrip("/")
        self._session = requests.Session()
        self._session.headers.update({"X-API-Key": api_key})
        self._session.auth = (username, password)  # password optional, see §1

    def _get(self, path: str, **kwargs) -> requests.Response:
        resp = self._session.get(f"{self._base_url}{path}", **kwargs)
        resp.raise_for_status()
        return resp

    # PLM
    def fields(self, twelve_nc: str) -> dict:
        return self._get(f"/windchill/fields/{twelve_nc}").json()

    def answers(self, twelve_nc: str) -> dict:
        return self._get(f"/windchill/answers/{twelve_nc}").json()

    def where_used(self, twelve_nc: str) -> dict:
        return self._get(f"/windchill/where-used/{twelve_nc}").json()

    def documents(self, twelve_nc: str) -> dict:
        return self._get(f"/windchill/documents/{twelve_nc}").json()

    def download_documents_zip(self, twelve_nc: str) -> bytes:
        return self._get(f"/windchill/documents/{twelve_nc}/download").content

    # PDM
    def pdm_part(self, document_id: str) -> dict:
        return self._get(f"/pdm/part/{document_id}").json()

    def pdm_sub_parts(self, document_id: str) -> dict:
        return self._get(f"/pdm/part/{document_id}/sub-parts").json()

    def pdm_drawing_pdf(self, document_id: str) -> bytes:
        return self._get(f"/pdm/part/{document_id}/drawing").content

    # Change Management (PLM)
    def change_notice_state(self, change_id: str) -> dict:
        """Get state, title, description of a ChangeNotice or Document.
        
        Args:
            change_id: Either OData ID (e.g., OR:wt.change2.WTChangeOrder2:261140)
                      or document number (e.g., D001544512).
        """
        return self._get(f"/windchill/change-notice/{change_id}").json()

    def change_notice_references(self, change_id: str) -> dict:
        """Get IDs of documents/changes referenced by a ChangeNotice.
        
        Args:
            change_id: Either OData ID or document number.
        """
        return self._get(f"/windchill/change-notice/{change_id}/references").json()

    def change_notice_references_with_state(self, change_id: str) -> dict:
        """Get referenced objects with their states (recursive). RECOMMENDED for full document info.
        
        Args:
            change_id: Either OData ID (e.g., OR:wt.change2.WTChangeOrder2:261140)
                      or document number (e.g., D001544512).
        
        Returns:
            Dict with document state, title, and all referenced objects with their states.
        """
        return self._get(f"/windchill/change-notice/{change_id}/references-with-state").json()

    def change_request_state(self, change_id: str) -> dict:
        """Get state, title, description of a ChangeRequest or Document.
        
        Args:
            change_id: Either OData ID or document number.
        """
        return self._get(f"/windchill/change-request/{change_id}").json()

    def change_request_references(self, change_id: str) -> dict:
        """Get IDs of documents/changes referenced by a ChangeRequest.
        
        Args:
            change_id: Either OData ID or document number.
        """
        return self._get(f"/windchill/change-request/{change_id}/references").json()

    def problem_report_state(self, problem_id: str) -> dict:
        """Get state, title, description of a ProblemReport or Document.
        
        Args:
            problem_id: Either OData ID or document number.
        """
        return self._get(f"/windchill/problem-report/{problem_id}").json()

    def problem_report_references(self, problem_id: str) -> dict:
        """Get IDs of documents/changes referenced by a ProblemReport.
        
        Args:
            problem_id: Either OData ID or document number.
        """
        return self._get(f"/windchill/problem-report/{problem_id}/references").json()

    def variance_state(self, variance_id: str) -> dict:
        """Get state, title, description of a Variance or Document.
        
        Args:
            variance_id: Either OData ID or document number.
        """
        return self._get(f"/windchill/variance/{variance_id}").json()

    def variance_references(self, variance_id: str) -> dict:
        """Get IDs of documents/changes referenced by a Variance.
        
        Args:
            variance_id: Either OData ID or document number.
        """
        return self._get(f"/windchill/variance/{variance_id}/references").json()


# Usage:
client = WindchillApiClient(
    base_url="https://dmrscreening.pic.philips.com:7071",
    api_key="wsso_xxx...",
    username="someone@philips.com",
)
print(client.fields("451220204002"))

# Change Management examples — both OData ID and document number formats work:
print(client.change_notice_state("D001544512"))  # Using document number
print(client.change_notice_state("OR:wt.change2.WTChangeOrder2:261140"))  # Using OData ID

# Get current state of document D001544512 and all its referenced documents (RECOMMENDED)
result = client.change_notice_references_with_state("D001544512")
print(f"Document state: {result['state']}")  # e.g., "Released"
print(f"Referenced documents: {result['references_with_state']}")  # List of all references with their states
```

---

## 6. curl examples

```bash
# Latest fields for a 12NC
curl https://dmrscreening.pic.philips.com:7071/windchill/fields/451220204002 \
  -H "X-API-Key: $WINDCHILL_API_KEY" \
  -u "someone@philips.com:"

# Download all linked documents as a ZIP
curl https://dmrscreening.pic.philips.com:7071/windchill/documents/451220204002/download \
  -H "X-API-Key: $WINDCHILL_API_KEY" \
  -u "someone@philips.com:" \
  -o 451220204002_documents.zip

# PDM part info
curl https://dmrscreening.pic.philips.com:7071/pdm/part/12345678 \
  -H "X-API-Key: $WINDCHILL_API_KEY" \
  -u "320024872:"

# PDM drawing PDF
curl https://dmrscreening.pic.philips.com:7071/pdm/part/12345678/drawing \
  -H "X-API-Key: $WINDCHILL_API_KEY" \
  -u "320024872:" \
  -o 12345678_drawing.pdf

# Change Management: Get ChangeNotice state using OData ID
curl https://dmrscreening.pic.philips.com:7071/windchill/change-notice/OR:wt.change2.WTChangeOrder2:261140 \
  -H "X-API-Key: $WINDCHILL_API_KEY" \
  -u "someone@philips.com:"

# Change Management: Get ChangeNotice state using document number (NEW)
curl https://dmrscreening.pic.philips.com:7071/windchill/change-notice/D001544512 \
  -H "X-API-Key: $WINDCHILL_API_KEY" \
  -u "someone@philips.com:"

# Change Management: Get ChangeNotice with references using OData ID
curl https://dmrscreening.pic.philips.com:7071/windchill/change-notice/OR:wt.change2.WTChangeOrder2:261140/references \
  -H "X-API-Key: $WINDCHILL_API_KEY" \
  -u "someone@philips.com:"

# Change Management: Get ChangeNotice references with their states (recursive) using OData ID
curl https://dmrscreening.pic.philips.com:7071/windchill/change-notice/OR:wt.change2.WTChangeOrder2:261140/references-with-state \
  -H "X-API-Key: $WINDCHILL_API_KEY" \
  -u "someone@philips.com:"

# Change Management: Get ChangeNotice state + all references with their states using document number (NEW) — RECOMMENDED
curl https://dmrscreening.pic.philips.com:7071/windchill/change-notice/D001544512/references-with-state \
  -H "X-API-Key: $WINDCHILL_API_KEY" \
  -u "someone@philips.com:"

# Change Management: Get ChangeRequest state
curl https://dmrscreening.pic.philips.com:7071/windchill/change-request/OR:wt.change2.WTChangeRequest2:123456 \
  -H "X-API-Key: $WINDCHILL_API_KEY" \
  -u "someone@philips.com:"

# Change Management: Get ProblemReport references
curl https://dmrscreening.pic.philips.com:7071/windchill/problem-report/OR:wt.change2.WTChangeIssue:789012/references \
  -H "X-API-Key: $WINDCHILL_API_KEY" \
  -u "someone@philips.com:"
```

---

## 7. PowerShell example

```powershell
$baseUrl = "https://dmrscreening.pic.philips.com:7071"
$apiKey  = $env:WINDCHILL_API_KEY
# Password is optional — an empty SecureString works fine; only the
# username matters.
$cred = New-Object System.Management.Automation.PSCredential(
    "someone@philips.com", (New-Object System.Security.SecureString))

$headers = @{ "X-API-Key" = $apiKey }

Invoke-RestMethod -Uri "$baseUrl/windchill/fields/451220204002" `
    -Headers $headers -Credential $cred -Authentication Basic

Invoke-RestMethod -Uri "$baseUrl/windchill/documents/451220204002/download" `
    -Headers $headers -Credential $cred -Authentication Basic `
    -OutFile "451220204002_documents.zip"
```

---

## 8. C# example (`HttpClient`)

```csharp
using System.Net.Http;
using System.Net.Http.Headers;
using System.Text;

var handler = new HttpClientHandler();
var client = new HttpClient(handler) { BaseAddress = new Uri("https://dmrscreening.pic.philips.com:7071") };
client.DefaultRequestHeaders.Add("X-API-Key", apiKey);

// Password is optional — an empty string is fine.
var basicAuth = Convert.ToBase64String(Encoding.UTF8.GetBytes($"{username}:"));
client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Basic", basicAuth);

var response = await client.GetAsync("/windchill/fields/451220204002");
response.EnsureSuccessStatusCode();
var json = await response.Content.ReadAsStringAsync();
```

---

## 9. JavaScript / Node.js example (`fetch`)

```javascript
const baseUrl = "https://dmrscreening.pic.philips.com:7071";
const apiKey = process.env.WINDCHILL_API_KEY;
// Password is optional — an empty string is fine.
const auth = Buffer.from(`${username}:`).toString("base64");

const resp = await fetch(`${baseUrl}/windchill/fields/451220204002`, {
  headers: {
    "X-API-Key": apiKey,
    "Authorization": `Basic ${auth}`,
  },
});
if (!resp.ok) throw new Error(`Request failed: ${resp.status}`);
const data = await resp.json();
```

---

## 10. Discovering endpoints programmatically

`GET /api/endpoints` (used by this service's own `/ui/` testing page) returns
a structured JSON catalog of every PLM/PDM endpoint — path, method, params,
and example values. It requires only a valid `X-API-Key` (no Basic Auth),
so it's a convenient way to keep another project's endpoint list in sync
without hard-coding it:

```bash
curl https://dmrscreening.pic.philips.com:7071/api/endpoints \
  -H "X-API-Key: $WINDCHILL_API_KEY"
```

---

## 11. Notes / gotchas

- **You don't need your Windchill/PDM password**: it's optional on every
  call — an empty value works fine. You're identified purely by your API
  key + allowlisted username.
- **A `403` doesn't always mean "not allowlisted"**: if your API key is
  restricted to specific username(s), a username outside that set gets
  `403` too, even if it's separately allowlisted. Check with your admin
  which username(s) your key is registered for.
- **Rate limiting**: calls are rate-limited per API key/IP and per
  username. A `429` means back off and retry after a short delay.
- **First PLM call is slow**: the first call overall triggers a ~20-30s
  SSO login; subsequent calls reuse a cached session and are fast. PDM has
  no such session — every PDM call is a fresh request.
- **Never share the admin token or hard-code secrets**: pass
  `WINDCHILL_API_KEY`/`WINDCHILL_USERNAME` via environment variables or
  your project's secret manager, not source code.
- **TLS**: the service is served over HTTPS (port 7071) — don't disable
  certificate verification in your HTTP client.
- **No `/openapi.json`**: this service intentionally does not expose a raw
  OpenAPI spec endpoint; use `/docs` (Swagger UI) or the endpoint table
  above/`/api/endpoints` as the source of truth instead.
