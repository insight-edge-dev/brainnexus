"""Compare a running sandbox API with an earlier export (preservation check, PROTOTYPE).

  python -I tools/sandbox/compare_api_state.py <export.json> <base-url> [--via-bff]

<base-url> is the backend (http://127.0.0.1:8000, bearer token read from .local/sandbox.env, never
printed) or, with --via-bff, the frontend (http://127.0.0.1:3100; the BFF adds the token itself).
Exit 0 when every exported record is present and unchanged. New records (added after the export)
are reported, not treated as differences. The audit chain must verify and keep the exported prefix.
"""

import json
import sys
import urllib.request
from pathlib import Path

export_path, base = sys.argv[1], sys.argv[2].rstrip("/")
via_bff = "--via-bff" in sys.argv
prefix = base + ("/api/sandbox" if via_bff else "/sandbox/v1")
headers = {}
if not via_bff:
    env = Path(__file__).resolve().parents[2] / ".local" / "sandbox.env"
    token = next(line.split("=", 1)[1].strip() for line in env.read_text(encoding="utf-8").splitlines()
                 if line.startswith("BN_SANDBOX_TOKEN="))
    headers["Authorization"] = f"Bearer {token}"


def get(path):
    req = urllib.request.Request(prefix + path, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as r:
        data = r.read()
        return json.loads(data) if "json" in r.headers.get("content-type", "") else data.decode("utf-8")


def all_items(path):
    items, cursor = [], None
    while True:
        page = get(path + "?limit=100" + (f"&cursor={cursor}" if cursor else ""))
        items.extend(page["items"])
        cursor = page.get("next_cursor")
        if not cursor:
            return items, page


ex = json.loads(Path(export_path).read_text(encoding="utf-8"))
problems, added = [], {}


def compare(name, old, new, key):
    newmap = {x[key]: x for x in new}
    for o in old:
        n = newmap.get(o[key])
        if n is None:
            problems.append(f"{name}: {o[key]} missing")
        elif n != o:
            diff = sorted(k for k in set(o) | set(n) if o.get(k) != n.get(k))
            problems.append(f"{name}: {o[key]} changed fields {diff}")
    added[name] = len(set(newmap) - {o[key] for o in old})


compare("brands", ex["brands"], all_items("/brands")[0], "brand_id")
compare("approvals", ex["approvals"], all_items("/approvals")[0], "approval_id")
compare("receipts", ex["receipts"], all_items("/receipts")[0], "receipt_id")
compare("workflows", ex["workflows"], all_items("/workflows/executions")[0], "id")
reqs = [get(f"/content-requests/{r['request_id']}") for r in all_items("/content-requests")[0]]
compare("content_requests", ex["content_requests"], reqs, "request_id")
for aid, meta in ex["assets"].items():
    try:
        m = get(f"/media/{aid}")
        m["content"] = get(f"/media/{aid}/content")
    except Exception as e:  # noqa: BLE001
        problems.append(f"asset {aid}: {e}")
        continue
    if m != meta:
        problems.append(f"asset {aid} changed")
audit_items, page = all_items("/audit")
old_audit = ex["audit"]["items"]
if [a["record_hash"] for a in audit_items[: len(old_audit)]] != [a["record_hash"] for a in old_audit]:
    problems.append("audit: exported chain prefix not preserved")
if not page["chain_valid"]:
    problems.append(f"audit: chain invalid ({page['chain_reason']})")
added["audit_rows"] = len(audit_items) - len(old_audit)
print(json.dumps({"base": base, "problems": problems, "added_since_export": added,
                  "audit_chain_valid": page["chain_valid"], "audit_reason": page["chain_reason"],
                  "content_requests": len(reqs), "assets_checked": len(ex["assets"])}, indent=1))
sys.exit(1 if problems else 0)
