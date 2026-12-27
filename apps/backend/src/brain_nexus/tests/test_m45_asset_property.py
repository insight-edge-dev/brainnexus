"""Mission 45 (TR01-01, migration 0099): every stored file says for which page or channel it was made and for whom. Throwaway database,
everything synthetic. The system names a file only where a record is certain; a person names the rest; brands and clients stay apart."""

from __future__ import annotations

import json
import secrets
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.media import media_jobs as mj
from brain_nexus.media.lifecycle import MediaAssetRegistry
from brain_nexus.media.rights import Provenance
from brain_nexus.media.store import LocalAssetStore
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic
from brain_nexus.tests.test_m41_lb_cloudinary_store import png

A, B = "tenant-m45ap", "tenant-m45aq"
ONE, TWO, SOLO = f"{A}-one", f"{A}-two", f"{B}-solo"  # ONE has two properties, the others one
TOK = {k: secrets.token_urlsafe(32) for k in ("editor", "admin", "viewer", "robot", "other", "pinned")}
TABLE = {TOK["editor"]: {"actor_id": "m45ap-editor", "roles": ["brand_editor"], "tenant_id": A, "human": True},
         TOK["admin"]: {"actor_id": "m45ap-admin", "roles": ["tenant_admin"], "tenant_id": A, "human": True},
         TOK["viewer"]: {"actor_id": "m45ap-viewer", "roles": ["viewer"], "tenant_id": A, "human": True},
         TOK["robot"]: {"actor_id": "m45ap-robot", "roles": ["brand_editor"], "tenant_id": A, "human": False},
         TOK["other"]: {"actor_id": "m45aq-editor", "roles": ["brand_editor"], "tenant_id": B, "human": True},
         TOK["pinned"]: {"actor_id": "m45ap-pinned", "roles": ["brand_editor"], "tenant_id": A, "brand_id": TWO, "human": True}}
LIB, UP = "/sandbox/v1/media/library", "/sandbox/v1/creative/assets"
SHOP, BLOG = f"{ONE}-shop", f"{ONE}-blog"


def H(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": f"m45ap-{uuid.uuid4()}"}


def ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:500]}"
    return r.json()


def no(r) -> tuple[int, str]:
    return r.status_code, r.json()["error_code"]


@pytest.fixture(scope="module")
def world(admin_engine):
    with admin_engine.begin() as c:
        for t, b in ((A, ONE), (A, TWO), (B, SOLO)):
            c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:t, :t) ON CONFLICT DO NOTHING"), {"t": t})
            c.execute(text("INSERT INTO brands (brand_id, tenant_id, name) VALUES (:b, :t, :b) ON CONFLICT DO NOTHING"), {"t": t, "b": b})
        for pid, t, b, who in ((SHOP, A, ONE, "People who order bread"), (BLOG, A, ONE, "People who bake at home"), (f"{TWO}-page", A, TWO, "Cafe owners"), (f"{SOLO}-page", B, SOLO, None)):
            c.execute(text("INSERT INTO properties (property_id, tenant_id, brand_id, slug, risk_class, name, identity) VALUES (:p, :t, :b, :p, 'STANDARD', :p, CAST(:i AS jsonb))"),
                      {"p": pid, "t": t, "b": b, "i": json.dumps({"audience": who} if who else {})})
        c.execute(text("UPDATE properties SET kind = 'adjacent' WHERE property_id = :p"), {"p": BLOG})
    yield admin_engine
    drop_m44_rows(admin_engine)


@pytest.fixture(scope="module")
def c(world, db, settings, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    root = tmp_path_factory.mktemp("m45ap")
    mp.setenv("BN_MEDIA_STORE_DIR", str(root / "store"))
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(root / "runs"))
    with inprocess.build_client(settings, db, TABLE) as client:
        client.store = LocalAssetStore(root / "store")  # type: ignore[attr-defined]
        yield client
    mp.undo()


def made(c, db, b: str, tag: str, *, t: str = A, run: str | None = None, frm: tuple[str, ...] = ()) -> str:
    """A file the software stores and registers, as a worker does."""
    rec = c.store.put(t, b, png(tag, 3, 3), Provenance(source="synthetic", license_status="SYNTHETIC", synthetic=True, derived_from=list(frm)), label=tag)
    mj.register_outputs(db, c.store, t, b, [rec.sha256], actor_id="worker", run=run)
    return rec.sha256


def of(db, b: str, sha: str, t: str = A) -> dict | None:
    a = MediaAssetRegistry(db).get(t, b, sha)
    assert a is not None
    return a["made_for"]


def short(m: dict | None) -> tuple | None:
    return None if m is None else (m["property_id"], m["audience"], m["basis"])


@pytest.fixture(scope="module")
def run(world) -> str:
    """A production run for the blog of brand ONE."""
    e = str(uuid.uuid4())
    with world.begin() as c:
        c.execute(text("INSERT INTO brain_executions (execution_id, tenant_id, brand_id, property_id, actor_id, correlation_id, idempotency_key, request_sha256, temporal_workflow_id,"
                       " status, objective, result) VALUES (:e, :t, :b, :p, 'x', 'c', :k, :h, :k, 'RUNNING', '{\"kind\": \"production_run_b9c\"}', '{}')"),
                  {"e": e, "t": A, "b": ONE, "p": BLOG, "k": f"m45ap-{e}", "h": "a" * 64})
    return e


def test_the_work_names_the_page_of_what_it_makes_and_nothing_is_guessed(c, db, run):
    home = (BLOG, "People who bake at home", "work")
    assert short(of(db, ONE, made(c, db, ONE, "by id", run=run))) == home
    video = made(c, db, ONE, "by tag", run=f"prod-{run[:8]}-render")  # what a media job carries
    assert short(of(db, ONE, video)) == home
    assert short(of(db, ONE, made(c, db, ONE, "by source", frm=(f"ref:script:production-run:{run}",)))) == home
    assert short(of(db, ONE, made(c, db, ONE, "cover", frm=(video,)))) == (*home[:2], "made_from")
    loose = made(c, db, ONE, "loose")
    assert of(db, ONE, loose) is None  # two pages and no record: open
    assert of(db, ONE, made(c, db, ONE, "mixed", frm=(video, loose))) is None
    made(c, db, ONE, "loose", run=run)  # the same file, now used by a run that is known
    assert short(of(db, ONE, loose)) == home
    assert short(of(db, TWO, made(c, db, TWO, "single"))) == (f"{TWO}-page", "Cafe owners", "only_property")
    assert short(of(db, SOLO, made(c, db, SOLO, "nobody written", t=B), B)) == (f"{SOLO}-page", None, "only_property")
    assert short(of(db, TWO, made(c, db, TWO, "foreign run", run=run))) == (f"{TWO}-page", "Cafe owners", "only_property")  # a run of another brand names nothing here


def test_an_upload_and_a_person_name_a_file_and_the_earlier_answer_stays(c, db, world):
    def up(tag: str, who: str = "editor", brand: str = ONE, **q):
        return c.post(UP, headers=H(who), params={"brand_id": brand, "label": tag, **q}, content=png(tag, 5, 5))

    assert short(ok(up("poster", property_id=SHOP), 201)["made_for"]) == (SHOP, "People who order bread", "person")
    whole = ok(up("wordmark", whole_brand=True), 201)["made_for"]
    assert whole["property_id"] is None and whole["audience"] == "People who bake at home; People who order bread"
    assert no(up("wrong", property_id=f"{TWO}-page")) == no(up("wrong", property_id=f"{SOLO}-page")) == (404, "PROPERTY_NOT_FOUND")
    assert no(up("both", property_id=SHOP, whole_brand=True)) == (422, "VALIDATION_FAILED")
    plain = ok(up("plain"), 201)
    assert plain["made_for"] is None
    sha, url = plain["sha256"], f"{LIB}/assets/{plain['sha256']}/made-for"
    listed = ok(c.get(LIB, headers=H("viewer"), params={"brand_id": ONE, "unnamed": True}))["items"]
    assert sha in {x["sha256"] for x in listed} and all(x["made_for"] is None for x in listed)
    before = next(x for x in ok(c.get(f"{LIB}/usage", headers=H("admin")))["brands"] if x["brand_id"] == ONE)["unnamed"]
    d = ok(c.post(url, headers=H("editor"), json={"brand_id": ONE, "property_id": SHOP}))
    assert (d["made_for"]["property_name"], d["made_for"]["named_by"]) == (SHOP, "m45ap-editor") and {p["property_id"] for p in d["properties"]} == {SHOP, BLOG}
    assert next(x for x in ok(c.get(f"{LIB}/usage", headers=H("admin")))["brands"] if x["brand_id"] == ONE)["unnamed"] == before - 1
    assert sha in {x["sha256"] for x in ok(c.get(LIB, headers=H("viewer"), params={"brand_id": ONE, "property_id": SHOP}))["items"]}
    assert d["made_for"]["property_kind"] == "branded" and {p["property_id"]: p["kind"] for p in d["properties"]} == {SHOP: "branded", BLOG: "adjacent"}
    near = ok(c.post(url, headers=H("editor"), json={"brand_id": ONE, "property_id": BLOG}))["made_for"]  # a page about a neighbouring subject
    assert (near["property_name"], near["property_kind"], near["audience"]) == (BLOG, "adjacent", "People who bake at home")
    ok(c.post(url, headers=H("admin"), json={"brand_id": ONE, "property_id": None}))
    ok(c.post(url, headers=H("admin"), json={"brand_id": ONE, "property_id": None}))  # the same answer again is no new line
    with world.connect() as conn:
        lines = conn.execute(text("SELECT s.property_id, s.named_by FROM media_asset_scopes s JOIN media_assets a USING (asset_id) WHERE a.sha256 = :s AND a.brand_id = :b ORDER BY seq"),
                             {"s": sha, "b": ONE}).tuples().all()
    assert lines == [(SHOP, "m45ap-editor"), (BLOG, "m45ap-editor"), (None, "m45ap-admin")]
    for who, body, want in (("viewer", {"brand_id": ONE, "property_id": SHOP}, 403), ("robot", {"brand_id": ONE, "property_id": SHOP}, 403), ("other", {"brand_id": SOLO, "property_id": None}, 404),
                            ("other", {"brand_id": ONE, "property_id": SHOP}, 404), ("pinned", {"brand_id": ONE, "property_id": SHOP}, 403), ("editor", {"brand_id": ONE, "property_id": f"{TWO}-page"}, 404)):
        assert c.post(url, headers=H(who), json=body).status_code == want, (who, body)


def test_the_database_keeps_brands_apart_and_the_history(c, db, world):
    sha = made(c, db, TWO, "walls")
    aid = MediaAssetRegistry(db).get(A, TWO, sha)["asset_id"]  # type: ignore[index]
    line = "INSERT INTO media_asset_scopes (asset_id, tenant_id, brand_id, property_id, basis, named_by) VALUES (CAST(:a AS uuid), :t, :b, :p, :k, 'x')"
    for args, why in (({"t": A, "b": TWO, "p": SHOP, "k": "person"}, "its own brand"), ({"t": A, "b": TWO, "p": f"{TWO}-page", "k": "work"}, "named already"),
                      ({"t": A, "b": TWO, "p": None, "k": "made_from"}, "check constraint|named already"), ({"t": A, "b": ONE, "p": SHOP, "k": "person"}, "row-level security|foreign key")):
        with pytest.raises(DBAPIError, match=why), db.scoped(A, TWO) as conn:
            conn.execute(text(line), {"a": aid, **args})
    for sql in ("UPDATE media_asset_scopes SET property_id = NULL", "DELETE FROM media_asset_scopes"):
        with pytest.raises(DBAPIError), db.scoped(A, TWO) as conn:
            conn.execute(text(sql))
    with db.scoped(A, ONE) as conn:  # another brand reads no line of it
        assert conn.execute(text("SELECT count(*) FROM media_asset_scopes WHERE asset_id = CAST(:a AS uuid)"), {"a": aid}).scalar() == 0


def test_0099_names_what_is_certain_goes_back_and_refuses_while_a_person_has_named(c, db, world, settings, run):
    mine = {"by run": made(c, db, ONE, "old by run"), "open": made(c, db, ONE, "old open"), "single": made(c, db, TWO, "old single")}
    with world.begin() as conn:
        conn.execute(text("UPDATE brain_executions SET result = CAST(:r AS jsonb) WHERE execution_id = CAST(:e AS uuid)"),
                     {"e": run, "r": json.dumps({"stages": [{"media": [{"asset_sha256": mine["by run"]}]}]})})
        assert conn.execute(text("SELECT count(*) FROM media_asset_scopes WHERE basis = 'person'")).scalar()  # from the tests above
        conn.execute(text("UPDATE properties SET kind = 'generic' WHERE kind = 'adjacent'"))  # 0104 has its own guard and is asked first
    with pytest.raises(DBAPIError, match="NAMED_FILES_PRESENT"):
        _alembic("downgrade", "0099_asset_property-1")
    drop_m44_rows(world)
    try:
        _alembic("downgrade", "0099_asset_property-1")
        with world.connect() as conn:
            assert conn.execute(text("SELECT to_regclass('media_asset_scopes')")).scalar() is None
            assert conn.execute(text("SELECT count(*) FROM privacy_rules WHERE table_name = 'media_asset_scopes'")).scalar() == 0
        _alembic("upgrade", "0099_asset_property")
        assert (short(of(db, ONE, mine["by run"])) or ())[::2] == (BLOG, "work") and of(db, ONE, mine["open"]) is None
        assert short(of(db, TWO, mine["single"])) == (f"{TWO}-page", "Cafe owners", "only_property")
        with world.connect() as conn:
            assert all(conn.execute(text("SELECT relforcerowsecurity FROM pg_class WHERE relname = ANY(:t)"), {
                "t": ["media_asset_scopes", "media_assets", "properties", "brain_executions", "provider_request_links", "privacy_rules"]}).scalars())
            assert conn.execute(text("SELECT count(*) FROM pg_policy WHERE polrelid = 'media_asset_scopes'::regclass AND polname = 'access_scope'")).scalar() == 1
    finally:
        drop_m44_rows(world)
        bootstrap.migrate(settings)
