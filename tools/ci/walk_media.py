"""Finished media for the rehearsal of a server (tools/ci/install_walk.sh, part recover), written and read by the application's own code in the
container of the API: python - make | file NAME | refused CODE | again NAME | now | wait N | connect | disconnect | look MANAGED UNKNOWN NAME... Invented client, invented Super
Admin, throwaway machine only. connect and disconnect are what the page Media storage does for a signed-in Super Admin."""
import hashlib
import json
import sys
import time

from sqlalchemy import text

from brain_nexus.config.settings import load_settings
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, operator_tenant
from brain_nexus.core.contracts import Scope
from brain_nexus.infra.db import Database
from brain_nexus.media import cloudinary_ops, deliverables, media_jobs
from brain_nexus.media import store_activation as sa
from brain_nexus.media.rights import Provenance

T, B, WHO = "walk-media", "walk-media-brand", "walk-editor"
s = load_settings()
db = Database(s.app_dsn())
cmd, *more = sys.argv[1:]
store = media_jobs.job_store(db=db)
content = lambda name: f"a finished file: {name}\n".encode()  # noqa: E731
sha = lambda name: hashlib.sha256(content(name)).hexdigest()  # noqa: E731


def who(role):
    return Principal(actor_id="owner@bn.test", roles=frozenset({role}), scope=Scope(tenant_id=operator_tenant(), brand_id=None, property_id=None), human=True)


if cmd == "make":
    with db.scoped(T) as c:
        c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:t, 'Walk media')"), {"t": T})
        c.execute(text("INSERT INTO brands (brand_id, tenant_id, name) VALUES (:b, :t, 'Walk media')"), {"b": B, "t": T})
elif cmd == "file":  # as a worker leaves a finished piece: on the disk of this server, on record, its second copy asked for
    made = Provenance(source="synthetic", license_status="SYNTHETIC", synthetic=True, recorded_by=WHO)
    store.put(T, B, content(more[0]), made, label=more[0])
    media_jobs.register_outputs(db, store, T, B, [sha(more[0])], actor_id=WHO, actor_human=True)
    if deliverables.managed(store):
        assert deliverables.enqueue(db, T, B, [(sha(more[0]), "video")], reason="FINAL_DELIVERABLE", source_ref="rehearsal", actor_id=WHO, actor_human=True) == 1
elif cmd == "refused":  # the same work at once, before anybody opened the store
    got = deliverables.run(db, store, T, B, actor_id=WHO, actor_human=True)
    assert got["stored"] == 0 and got["stopped_by"] == more[0], got
elif cmd == "again":  # the button of the page: try the upload once more
    deliverables.retry(db, T, B, sha(more[0]))
    assert deliverables.run(db, store, T, B, actor_id=WHO, actor_human=True)["stored"] == 1
elif cmd == "now":  # one open upload at once; the walk waits for the API only once, because each such wait takes two minutes
    got = deliverables.run(db, store, T, B, actor_id=WHO, actor_human=True)
    with db.scoped(T, B) as c:  # the API may have been faster
        assert not c.execute(text("SELECT count(*) FROM media_upload_tasks WHERE state <> 'STORED'")).scalar_one(), got
elif cmd == "wait":  # the API that runs sends by itself; this program only looks
    for _ in range(100):
        with db.scoped(T, B) as c:
            tasks = [tuple(r) for r in c.execute(text("SELECT state, attempts, last_code FROM media_upload_tasks ORDER BY created_at"))]
        if sum(t[0] == "STORED" for t in tasks) == int(more[0]):
            break
        time.sleep(3)
    else:
        raise SystemExit(f"not sent: {tasks}")
elif cmd == "connect":
    limits = {"uploads": 20, "total_gb": 1, "file_mb": 10, "no_extra_cost": True, "reason": "rehearsal of a server"}
    try:
        sa.connect(db, s, who("support_viewer"), **limits)
    except ClientError as e:
        assert e.code == "PLATFORM_ADMIN_REQUIRED", e.code
    else:
        raise SystemExit("somebody else opened the store")
    assert sa.connect(db, s, who("platform_admin"), **limits)["open"]
elif cmd == "disconnect":
    assert not sa.disconnect(db, s, who("platform_admin"), reason="the rehearsal is over")["open"]
elif cmd == "look":  # how many have a second copy on record, how many lie there without a record, and every file by its name
    managed, unknown, *names = int(more[0]), int(more[1]), *more[2:]
    disk = store.working if deliverables.managed(store) else store
    for n in names:
        assert disk.get(T, B, sha(n)) == content(n), n
    records = cloudinary_ops.db_objects(db, T, B)
    assert len(records) == managed, records
    if deliverables.managed(store):
        for r in records:
            assert hashlib.sha256(store.managed.get(T, B, r["sha256"])).hexdigest() == r["sha256"]
        r = cloudinary_ops.reconcile(db, store, T, B)
        assert (r["matched"], len(r["orphaned"]), r["missing"], r["mismatched"]) == (managed, unknown, [], []), r
    print(json.dumps({"on_this_server": len(names), "second_copy": managed, "there_without_a_record": unknown}))
else:
    raise SystemExit("unknown: " + cmd)
