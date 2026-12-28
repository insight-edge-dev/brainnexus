"""Rows and a file for the rehearsal of a server (tools/ci/install_walk.sh, part promote), written by the application's own code
inside its container: python - make | consent NAME | show. Invented names, throwaway machine only."""
import hashlib
import os
import sys
from pathlib import Path

from sqlalchemy import text

from brain_nexus.config.settings import load_settings
from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Scope
from brain_nexus.infra.db import Database
from brain_nexus.memory import revocation

T, B, WHO = "walk-client", "walk-brand", "walk-editor"
s = load_settings()
db = Database(s.app_dsn())


def consent(name):
    """A withdrawn consent: a row, an entry of the audit trail and an entry of the record of deletions."""
    p = Principal(actor_id=WHO, roles=frozenset({"brand_editor"}), scope=Scope(tenant_id=T, brand_id=B, property_id=None), human=True)
    revocation.revoke_presenter_consent(db, s, p, B, name, "rehearsal", revocation.TombstoneLedger.from_settings(s))


if sys.argv[1] == "make":
    with db.scoped(T) as c:
        c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:t, 'Walk client')"), {"t": T})
        c.execute(text("INSERT INTO brands (brand_id, tenant_id, name) VALUES (:b, :t, 'Walk brand')"), {"b": B, "t": T})
    data = b"a stored file"
    sha = hashlib.sha256(data).hexdigest()
    key = f"{T}/{B}/objects/{sha[:2]}/{sha}"
    f = Path(os.environ["BN_MEDIA_STORE_DIR"]) / key
    f.parent.mkdir(parents=True)
    f.write_bytes(data)
    with db.scoped(T, B) as c:
        c.execute(text("INSERT INTO media_assets (asset_id, tenant_id, brand_id, sha256, backend, storage_key, byte_size, source, license_status,"
                       " synthetic, provenance, rights_status, retention_days, expires_at, registered_by, registered_human) VALUES (gen_random_uuid(),"
                       " :t, :b, :s, 'local', :k, :n, 'manual_upload', 'UNKNOWN', false, '{}', 'BLOCKED', 30, now() + interval '30 days', :w, true)"),
                  {"t": T, "b": B, "s": sha, "k": key, "n": len(data), "w": WHO})
    consent("presenter-before")
elif sys.argv[1] == "consent":
    consent(sys.argv[2])
with db.scoped(T, B) as c:
    names = [r[0] for r in c.execute(text("SELECT subject_id FROM revocation_tombstones ORDER BY 1"))]
print("rows:", T, "withdrawn:", ",".join(names), "record:", len(revocation.TombstoneLedger.from_settings(s).records()))
