"""Seed synthetic sandbox rows into the BN_ENV database (PROTOTYPE, local dev only; normally bn_sandbox_dev).

Idempotent. Uses admin credentials only to insert neutral synthetic tenants,
brands, properties and 4 sandbox approval items. No client data, no secrets.

Usage: BN_ENV=dev uv run python scripts/seed_sandbox.py
"""

from __future__ import annotations

import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sqlalchemy import create_engine, text  # noqa: E402

from brain_nexus.agents.central_brain import seed_knowledge  # noqa: E402
from brain_nexus.config.settings import load_settings  # noqa: E402
from brain_nexus.core.commercial import work_exceptions  # noqa: E402
from brain_nexus.core.property_gate import ALL_ON  # noqa: E402
from brain_nexus.memory.brand_memory import embed  # noqa: E402

TENANTS = [("tenant-synthetic-1", "Tenant 1 (synthetic)"), ("tenant-synthetic-2", "Tenant 2 (synthetic)")]
BRANDS = [
    ("brand-synthetic-a", "tenant-synthetic-1", "Brand A (synthetic)"),
    ("brand-synthetic-b", "tenant-synthetic-1", "Brand B (synthetic)"),
    ("brand-synthetic-c", "tenant-synthetic-2", "Brand C (synthetic)"),
]
PROPERTIES = [
    ("property-synthetic-a1", "tenant-synthetic-1", "brand-synthetic-a", "standard-demo", "STANDARD"),
    ("property-synthetic-a2", "tenant-synthetic-1", "brand-synthetic-a", "generic-trading", "REGULATED"),
    ("property-synthetic-b1", "tenant-synthetic-1", "brand-synthetic-b", "standard-demo-2", "STANDARD"),
    ("property-synthetic-c1", "tenant-synthetic-2", "brand-synthetic-c", "standard-demo-3", "STANDARD"),
]
APPROVALS = [
    ("sandbox-approval-content-1", "brand-synthetic-a", "property-synthetic-a1",
     "sandbox:content:explainer", "a" * 64, "standard", "Educational explainer draft (synthetic)"),
    ("sandbox-approval-regulated-1", "brand-synthetic-a", "property-synthetic-a2",
     "sandbox:regulated:market-education", "b" * 64, "regulated", "Market-education short script (synthetic)"),
    ("sandbox-approval-signal-1", "brand-synthetic-a", "property-synthetic-a1",
     "sandbox:signal:daily-signal", "c" * 64, "regulated", "Daily buy/sell signal post (synthetic)"),
    ("sandbox-approval-content-2", "brand-synthetic-b", "property-synthetic-b1",
     "sandbox:content:community-update", "d" * 64, "standard", "Community update draft (synthetic)"),
]


def main() -> int:
    s = load_settings()
    eng = create_engine(s.admin_dsn(s.db.name))
    now = datetime.now(timezone.utc)
    with eng.begin() as c:
        for tid, name in TENANTS:
            c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:t, :n) ON CONFLICT (tenant_id) DO NOTHING"),
                      {"t": tid, "n": name})
            work_exceptions.seeded(c, tid)
            c.execute(text("INSERT INTO internal_test_clients (tenant_id, marked_by) VALUES (:t, 'seed_sandbox') ON CONFLICT"
                           " DO NOTHING"), {"t": tid})  # Mission 44: the only clients development tests may use
        for bid, tid, name in BRANDS:
            c.execute(text("INSERT INTO brands (brand_id, tenant_id, name) VALUES (:b, :t, :n)"
                           " ON CONFLICT (brand_id) DO NOTHING"), {"b": bid, "t": tid, "n": name})
        for pid, tid, bid, slug, risk in PROPERTIES:
            c.execute(text("INSERT INTO properties (property_id, tenant_id, brand_id, slug, risk_class, status, switches)"
                           " VALUES (:p, :t, :b, :s, :r, 'active', CAST(:on AS jsonb)) ON CONFLICT (property_id) DO NOTHING"),
                      {"p": pid, "t": tid, "b": bid, "s": slug, "r": risk, "on": ALL_ON})
        for key, brand, prop, subject, sha, risk, title in APPROVALS:
            aid = uuid.uuid5(uuid.NAMESPACE_URL, f"bn-sandbox-approval:{key}")
            subject_full = f"{subject}" if title.lower() in subject.lower() else f"{subject}:{title}"
            c.execute(text(
                "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256,"
                " author_id, risk_class, level, decision, source, synthetic, created_at, approver_kind)"
                " VALUES (:a, 'tenant-synthetic-1', :b, :p, :s, :h, 'sandbox-agent', :r, 'sandbox_review',"
                " 'PENDING', 'SYNTHETIC', true, :c, NULL) ON CONFLICT (approval_id) DO NOTHING"),
                {"a": aid, "b": brand, "p": prop, "s": subject_full, "h": sha, "r": risk, "c": now})
        # Synthetic brand-knowledge pack for Central Brain V1 (brand A only; provenance marks it synthetic).
        has_kind = c.execute(text("SELECT 1 FROM information_schema.columns WHERE table_name='memory_items'"
                                  " AND column_name='kind'")).first()
        if has_kind:
            for kind, title, content, tags in seed_knowledge.ITEMS + seed_knowledge.VISUAL_ITEMS:
                iid = uuid.uuid5(uuid.NAMESPACE_URL, f"bn-sandbox-knowledge:brand-synthetic-a:{kind}:{title}")
                c.execute(text(
                    "INSERT INTO memory_items (item_id, tenant_id, brand_id, property_id, content, embedding, trust,"
                    " kind, title, source_ref, version, status, tags, content_sha256, created_by)"
                    " VALUES (:i, 'tenant-synthetic-1', 'brand-synthetic-a', NULL, :c, CAST(:e AS vector), 'trusted',"
                    " :k, :t, :s, 1, 'active', :tags, encode(sha256(convert_to(:c, 'UTF8')), 'hex'), 'sandbox-seed')"
                    " ON CONFLICT (item_id) DO NOTHING"),
                    {"i": iid, "c": content, "e": embed(content), "k": kind, "t": title, "s": seed_knowledge.SOURCE_REF,
                     "tags": list(tags)})
    eng.dispose()
    print("seeded synthetic sandbox data into", s.db.name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
